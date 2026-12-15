import re
from typing import Optional

from catalog_search import search
from confirmation import review
from tool_errors import BusinessError, cleanup, error_response


_INT_MAX = 2_147_483_647

_OPERATIONS = {
    "check_stock",
    "list_movements",
    "list_write_offs",
    "add_stock",
    "remove_stock",
    "return_stock",
}

_PERMISSIONS = {
    "operator": _OPERATIONS,
    "admin": _OPERATIONS | {"write_off"},
}


_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"


def _validate_quantity(quantity: int) -> None:
    if type(quantity) is not int or not 1 <= quantity <= _INT_MAX:
        raise BusinessError("INVALID_QUANTITY")


def _balance_after_credit(balance: int, quantity: int) -> int:
    if balance > _INT_MAX - quantity:
        raise BusinessError("BALANCE_OVERFLOW")
    return balance + quantity


def _event(action, item_id, quantity, request_id):
    def number(v):
        return v if type(v) is int and 0 < v <= _INT_MAX else None

    return dict(action=action, user_id=None, item_id=number(item_id),
                quantity=number(quantity), origin=None, result="REJECTED",
                request_id=request_id if re.fullmatch(_UUID, request_id) else None)


def _record_event(db, event):
    db.execute("""
        INSERT INTO inventory_events
            (user_id, item_id, quantity, request_id, action, origin, result)
        VALUES (:user_id, :item_id, :quantity, :request_id, :action, :origin, :result)
    """, event)


def _finish(db, event, origin=None):
    event["origin"] = origin
    event["result"] = "FAILURE"
    try:
        _record_event(db, dict(event, result="SUCCESS"))
    except Exception:
        raise RuntimeError("Audit unavailable.") from None
    event["result"] = "UNCERTAIN"
    db.commit()
    event["result"] = "SUCCESS"


def _record_rejection_or_failure(event, session_factory):
    if event["result"] in ("SUCCESS", "PREVIEW"):
        return
    try:
        audit = session_factory()
        try:
            _record_event(audit, event)
            audit.commit()
        finally:
            audit.close()
    except Exception:
        import logging
        logging.getLogger(__name__).error("Inventory audit unavailable")


def _get_user_id(
    db,
    email: str,
    *,
    action: str,
    event=None,
) -> int:
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        raise BusinessError("ACCESS_DENIED")

    row = db.execute(
        "SELECT id, role FROM users "
            "WHERE email = :email AND active = TRUE LIMIT 1",
        {"email": email},
    ).fetchone()

    if row and event is not None:
        event["user_id"] = int(row["id"])
    if not row or action not in _PERMISSIONS.get(row["role"], ()):
        raise BusinessError("ACCESS_DENIED")

    return int(row["id"])


def _review_request(db, user_id, request_id, plan, confirm, preview_id):
    if not re.fullmatch(_UUID, request_id):
        raise BusinessError("INVALID_REQUEST_ID")
    params = {"user_id": user_id, "request_id": request_id}
    if not confirm and db.execute(
        "SELECT 1 FROM requests WHERE user_id=:user_id AND request_id=:request_id",
        params,
    ).fetchone():
        raise BusinessError("DUPLICATE_REQUEST")
    plan["request_id"] = request_id
    preview = review(user_id, plan, confirm, preview_id)
    if preview:
        return preview
    db.reserve_request(params)


def _update_one(db, sql, params):
    if db.execute(sql, params).rowcount != 1:
        raise BusinessError("BALANCE_CONFLICT")


def _change_balance(db, item, delta):
    _update_one(
        db,
        """UPDATE items SET quantity = quantity + :delta
           WHERE id = :id AND active = TRUE AND quantity = :balance
             AND quantity + :delta BETWEEN 0 AND :maximum""",
        {"id": item["id"], "balance": item["quantity"], "delta": delta, "maximum": _INT_MAX},
    )


def _settle_issue(db, item, issue, quantity):
    _update_one(
        db,
        """UPDATE movements SET settled_quantity = settled_quantity + :deduction
           WHERE id = :id AND item_id = :item AND movement_type = 'ISSUE'
             AND quantity - settled_quantity = :balance
             AND :deduction > 0 AND :deduction <= quantity - settled_quantity""",
        {"id": issue["id"], "item": item["id"], "balance": issue["outstanding_quantity"],
         "deduction": quantity},
    )


def _item_for_write(db, item_id, name):
    if type(item_id) is not int or not 1 <= item_id <= _INT_MAX or not name.strip():
        raise BusinessError("INVALID_ITEM_IDENTITY")
    row = db.execute(
        "SELECT id, name, category, brand, quantity FROM items WHERE id = :id AND active = TRUE",
        {"id": item_id},
    ).fetchone()
    if not row or row["name"] != name:
        raise BusinessError("INVALID_ITEM")
    return dict(row)


def _filter_destination(issues, destination):
    if destination is None:
        return issues
    if not destination.strip():
        raise BusinessError("EMPTY_DESTINATION")
    return [s for s in issues if destination.strip() in (s["destination_department"], s["received_by"])]


def _find_active_items(db, query: str) -> list[dict]:
    rows = db.execute(
        """
            SELECT id, name, category, brand, quantity
            FROM items
            WHERE active = TRUE
            ORDER BY category, name
        """
    ).fetchall()
    return search([dict(row) for row in rows], query)


def check_stock(
    session_factory,
    email: str,
    query: Optional[str] = None,
    include_zero_stock: bool = False,
) -> dict:
    db = session_factory()
    try:
        _get_user_id(db, email, action="check_stock")
        items = _find_active_items(db, query or "")
        if not include_zero_stock:
            items = [i for i in items if i["quantity"] > 0]

        total_units = sum(i["quantity"] for i in items)
        return {
            "status": "success",
            "filter": query or "all",
            "total_models": len(items),
            "total_units": total_units,
            "items": items,
        }
    except Exception as e:
        return error_response(e)
    finally:
        cleanup(db.close)


def add_stock(
    session_factory,
    email: str,
    request_id: str,
    item_id: int,
    name: str,
    quantity: int,
    notes: Optional[str] = None,
    confirm: bool = False,
    preview_id: Optional[str] = None,
) -> dict:
    event = _event("add_stock", item_id, quantity, request_id)
    db = session_factory()
    try:
        user_id = _get_user_id(db, email, action="add_stock", event=event)
        _validate_quantity(quantity)

        item = _item_for_write(db, item_id, name)
        new_balance = _balance_after_credit(item["quantity"], quantity)
        plan = {
            "action": "add_stock", "quantity": quantity,
            "item": item, "notes": notes, "new_balance": new_balance,
        }
        preview = _review_request(db, user_id, request_id, plan, confirm, preview_id)
        if preview:
            event["result"] = "PREVIEW"
            return preview
        _change_balance(db, item, quantity)

        db.execute(
            """
                INSERT INTO movements (item_id, user_id, movement_type, quantity, notes)
                VALUES (:item_id, :user_id, 'RECEIPT', :quantity, :notes)
            """,
            {
                "item_id": item_id,
                "user_id": user_id,
                "quantity": quantity,
                "notes": notes,
            },
        )
        _finish(db, event)

        return {
            "status": "success",
            "item": name,
            "quantity_added": quantity,
            "new_balance": new_balance,
            "message": f"Added '{name}'. New balance: {new_balance}.",
        }
    except Exception as e:
        if event["result"] == "REJECTED" and not isinstance(e, BusinessError):
            event["result"] = "FAILURE"
        cleanup(db.rollback)
        return error_response(e, event["result"])
    finally:
        cleanup(db.close)
        _record_rejection_or_failure(event, session_factory)


def remove_stock(
    session_factory,
    email: str,
    request_id: str,
    item_id: int,
    query: str,
    quantity: int,
    destination_department: Optional[str] = None,
    received_by: Optional[str] = None,
    notes: Optional[str] = None,
    confirm: bool = False,
    preview_id: Optional[str] = None,
) -> dict:
    event = _event("remove_stock", item_id, quantity, request_id)
    db = session_factory()
    try:
        user_id = _get_user_id(db, email, action="remove_stock", event=event)
        _validate_quantity(quantity)

        if (
            destination_department
            and received_by
            and destination_department.strip().lower() == received_by.strip().lower()
        ):
            destination_department = None

        if not (destination_department and destination_department.strip()) and not (
            received_by and received_by.strip()
        ):
            return {
                "status": "error",
                "message": "Provide a destination department or recipient.",
            }

        item = _item_for_write(db, item_id, query)
        if item["quantity"] < quantity:
            return {
                "status": "error",
                "message": (
                    f"Insufficient stock for '{item['name']}'. "
                    f"Available: {item['quantity']}, requested: {quantity}."
                ),
            }

        new_balance = item["quantity"] - quantity
        plan = {
            "action": "remove_stock", "quantity": quantity,
            "item": item, "query": query, "new_balance": new_balance,
            "department": destination_department, "person": received_by, "notes": notes,
        }
        preview = _review_request(db, user_id, request_id, plan, confirm, preview_id)
        if preview:
            event["result"] = "PREVIEW"
            return preview
        _change_balance(db, item, -quantity)
        db.execute(
            """
                INSERT INTO movements
                    (item_id, user_id, movement_type, quantity, destination_department, received_by, notes)
                VALUES
                    (:item_id, :user_id, 'ISSUE', :quantity, :department, :person, :note)
            """,
            {
                "item_id": item["id"],
                "user_id": user_id,
                "quantity": quantity,
                "department": destination_department.strip() if destination_department else None,
                "person": received_by.strip() if received_by else None,
                "note": notes,
            },
        )
        _finish(db, event)

        destination_text = " / ".join(
            [p for p in [received_by, destination_department] if p and p.strip()]
        )
        return {
            "status": "success",
            "item": item["name"],
            "quantity_removed": quantity,
            "destination_department": destination_department,
            "received_by": received_by,
            "new_balance": new_balance,
            "message": f"Issued {quantity} x '{item['name']}' to {destination_text}. New balance: {new_balance}.",
        }
    except Exception as e:
        if event["result"] == "REJECTED" and not isinstance(e, BusinessError):
            event["result"] = "FAILURE"
        cleanup(db.rollback)
        return error_response(e, event["result"])
    finally:
        cleanup(db.close)
        _record_rejection_or_failure(event, session_factory)


def write_off(
    session_factory,
    email: str,
    request_id: str,
    item_id: int,
    query: str,
    quantity: int = 1,
    origin: Optional[str] = None,
    department_or_person: Optional[str] = None,
    reason: Optional[str] = None,
    confirm: bool = False,
    preview_id: Optional[str] = None,
) -> dict:
    event = _event("write_off", item_id, quantity, request_id)
    db = session_factory()
    try:
        user_id = _get_user_id(db, email, action="write_off", event=event)
        _validate_quantity(quantity)

        normalized_origin = origin.strip().upper() if origin else None
        if normalized_origin and normalized_origin not in ("STOCK", "DISTRIBUTED"):
            return {
                "status": "error",
                "message": "Invalid origin. Use 'STOCK' or 'DISTRIBUTED'.",
            }

        item = _item_for_write(db, item_id, query)

        issue_filters = [
            "m.item_id = :item_id",
            "m.movement_type = 'ISSUE'",
            "(m.quantity - m.settled_quantity) > 0",
        ]
        issue_params = {"item_id": item["id"]}
        outstanding_issues = db.execute(
            f"""
                SELECT
                    m.id,
                    (m.quantity - m.settled_quantity) AS outstanding_quantity,
                    m.destination_department,
                    m.received_by
                FROM movements m
                WHERE {' AND '.join(issue_filters)}
                ORDER BY m.moved_at ASC, m.id ASC
            """,
            issue_params,
        ).fetchall()
        outstanding_issues = [dict(s) for s in outstanding_issues]
        outstanding_issues = _filter_destination(outstanding_issues, department_or_person)
        total_distributed = sum(s["outstanding_quantity"] for s in outstanding_issues)
        stock_balance = item["quantity"]

        if department_or_person is not None and normalized_origin == "STOCK":
            raise BusinessError("INVALID_ORIGIN")
        if not normalized_origin:
            if department_or_person and department_or_person.strip():
                normalized_origin = "DISTRIBUTED"
            elif total_distributed > 0 and stock_balance == 0:
                normalized_origin = "DISTRIBUTED"
            elif stock_balance > 0 and total_distributed == 0:
                normalized_origin = "STOCK"
            elif stock_balance > 0 and total_distributed > 0:
                return {
                    "status": "ambiguous",
                    "message": (
                        f"'{item['name']}' has {stock_balance} units in stock "
                        f"and {total_distributed} distributed. Ask which source to use."
                    ),
                    "stock_balance": stock_balance,
                    "distributed": outstanding_issues,
                }
            else:
                return {
                    "status": "not_found",
                    "message": f"No units of '{item['name']}' are available for write-off.",
                }

        if normalized_origin == "STOCK":
            if stock_balance < quantity:
                return {
                    "status": "error",
                    "message": (
                        f"Insufficient physical stock for '{item['name']}'. "
                        f"Available: {stock_balance}, requested: {quantity}."
                    ),
                }
            new_balance = stock_balance - quantity
            plan = {
                "action": "write_off", "quantity": quantity,
                "item": item, "query": query, "reason": reason,
                "department_or_person": department_or_person,
                "origin": normalized_origin, "new_balance": new_balance,
            }
            preview = _review_request(db, user_id, request_id, plan, confirm, preview_id)
            if preview:
                event["result"] = "PREVIEW"
                return preview
            _change_balance(db, item, -quantity)
            db.execute(
                """
                    INSERT INTO write_offs
                        (item_id, user_id, origin, quantity, reason)
                    VALUES
                        (:item_id, :user_id, 'STOCK', :qty, :reason)
                """,
                {
                    "item_id": item["id"],
                    "user_id": user_id,
                    "qty": quantity,
                    "reason": reason or "Stock write-off",
                },
            )
            _finish(db, event, normalized_origin)
            return {
                "status": "success",
                "origin": "STOCK",
                "item": item["name"],
                "quantity_written_off": quantity,
                "new_balance": new_balance,
                "message": f"Wrote off {quantity} x '{item['name']}' from stock. New balance: {new_balance}.",
            }

        if total_distributed < quantity:
            return {
                "status": "error",
                "message": (
                    f"Cannot write off {quantity} distributed units of '{item['name']}'. "
                    f"Outstanding units: {total_distributed}."
                ),
            }

        distinct_destinations = {
            (s["destination_department"] or "", s["received_by"] or "") for s in outstanding_issues
        }
        if len(distinct_destinations) > 1:
            return {
                "status": "ambiguous",
                "message": f"'{item['name']}' has multiple destinations. Ask which department or person to use.",
                "options": outstanding_issues,
            }

        plan = {
            "action": "write_off", "quantity": quantity,
            "item": item, "query": query, "reason": reason,
            "department_or_person": department_or_person,
            "origin": normalized_origin, "new_balance": stock_balance, "issues": outstanding_issues,
        }
        preview = _review_request(db, user_id, request_id, plan, confirm, preview_id)
        if preview:
            event["result"] = "PREVIEW"
            return preview
        remaining = quantity
        for s in outstanding_issues:
            if remaining <= 0:
                break
            deduction = min(remaining, s["outstanding_quantity"])
            _settle_issue(db, item, s, deduction)
            db.execute(
                """
                    INSERT INTO write_offs
                        (item_id, user_id, movement_id, origin, quantity, source_department, source_person, reason)
                    VALUES
                        (:item_id, :user_id, :movement_id, 'DISTRIBUTED', :qty, :department, :person, :reason)
                """,
                {
                    "item_id": item["id"],
                    "user_id": user_id,
                    "movement_id": s["id"],
                    "qty": deduction,
                    "department": s["destination_department"],
                    "person": s["received_by"],
                    "reason": reason or "Distributed equipment write-off",
                },
            )
            remaining -= deduction

        _finish(db, event, normalized_origin)
        return {
            "status": "success",
            "origin": "DISTRIBUTED",
            "item": item["name"],
            "quantity_written_off": quantity,
            "unchanged_balance": stock_balance,
            "message": f"Wrote off {quantity} distributed units of '{item['name']}'. Balance unchanged at {stock_balance}.",
        }
    except Exception as e:
        if event["result"] == "REJECTED" and not isinstance(e, BusinessError):
            event["result"] = "FAILURE"
        cleanup(db.rollback)
        return error_response(e, event["result"])
    finally:
        cleanup(db.close)
        _record_rejection_or_failure(event, session_factory)


def return_stock(
    session_factory,
    email: str,
    request_id: str,
    item_id: int,
    query: str,
    quantity: int = 1,
    department_or_person: Optional[str] = None,
    reason: Optional[str] = None,
    confirm: bool = False,
    preview_id: Optional[str] = None,
) -> dict:
    event = _event("return_stock", item_id, quantity, request_id)
    db = session_factory()
    try:
        user_id = _get_user_id(db, email, action="return_stock", event=event)
        _validate_quantity(quantity)

        item = _item_for_write(db, item_id, query)
        filters = [
            "m.item_id = :item_id",
            "m.movement_type = 'ISSUE'",
            "(m.quantity - m.settled_quantity) > 0",
        ]
        params = {"item_id": item["id"]}
        issues = db.execute(
            f"""
                SELECT m.id, (m.quantity - m.settled_quantity) AS outstanding_quantity, m.destination_department, m.received_by
                FROM movements m
                WHERE {' AND '.join(filters)}
                ORDER BY m.moved_at ASC, m.id ASC
            """,
            params,
        ).fetchall()
        issues = [dict(s) for s in issues]
        issues = _filter_destination(issues, department_or_person)
        if len({(r["destination_department"], r["received_by"]) for r in issues}) > 1:
            return {"status": "ambiguous", "message": "Specify a single destination."}
        total_outstanding = sum(s["outstanding_quantity"] for s in issues)

        if total_outstanding < quantity:
            return {
                "status": "error",
                "message": f"Cannot return {quantity} units of '{item['name']}'. Outstanding units: {total_outstanding}.",
            }

        new_balance = _balance_after_credit(item["quantity"], quantity)
        plan = {
            "action": "return_stock", "quantity": quantity,
            "item": item, "query": query, "reason": reason,
            "department_or_person": department_or_person,
            "issues": issues, "new_balance": new_balance,
        }
        preview = _review_request(db, user_id, request_id, plan, confirm, preview_id)
        if preview:
            event["result"] = "PREVIEW"
            return preview
        remaining = quantity
        for s in issues:
            if remaining <= 0:
                break
            deduction = min(remaining, s["outstanding_quantity"])
            _settle_issue(db, item, s, deduction)
            remaining -= deduction

        _change_balance(db, item, quantity)
        db.execute(
            """
                INSERT INTO movements
                    (item_id, user_id, movement_type, quantity, destination_department, notes)
                VALUES
                    (:item_id, :user_id, 'RETURN', :qty, :department, :note)
            """,
            {
                "item_id": item["id"],
                "user_id": user_id,
                "qty": quantity,
                "department": department_or_person.strip() if department_or_person else None,
                "note": reason or "Returned to stock",
            },
        )
        _finish(db, event)
        return {
            "status": "success",
            "item": item["name"],
            "quantity_returned": quantity,
            "new_balance": new_balance,
            "message": f"Returned {quantity} x '{item['name']}'. New balance: {new_balance}.",
        }
    except Exception as e:
        if event["result"] == "REJECTED" and not isinstance(e, BusinessError):
            event["result"] = "FAILURE"
        cleanup(db.rollback)
        return error_response(e, event["result"])
    finally:
        cleanup(db.close)
        _record_rejection_or_failure(event, session_factory)


def list_movements(
    session_factory,
    email: str,
    query: Optional[str] = None,
    destination_or_person: Optional[str] = None,
    movement_type: Optional[str] = None,
    include_settled: bool = False,
    limit: int = 50,
) -> dict:
    db = session_factory()
    try:
        _get_user_id(db, email, action="list_movements")
        filters = ["1=1"]
        params = {"limit": max(1, min(limit, 200))}

        if movement_type and movement_type.strip():
            normalized_type = movement_type.strip().upper()
            filters.append("m.movement_type = :movement_type")
            params["movement_type"] = normalized_type
            if normalized_type == "ISSUE" and not include_settled:
                filters.append("(m.quantity - m.settled_quantity) > 0")
        elif not include_settled:
            filters.append("(m.movement_type <> 'ISSUE' OR (m.quantity - m.settled_quantity) > 0)")

        if destination_or_person and destination_or_person.strip():
            filters.append(
                "(m.destination_department LIKE :dest OR m.received_by LIKE :dest)"
            )
            params["dest"] = f"%{destination_or_person.strip()}%"

        if query and query.strip():
            filters.append(
                "(i.name LIKE :query OR i.category LIKE :query OR COALESCE(i.brand, '') LIKE :query)"
            )
            params["query"] = f"%{query.strip()}%"

        where_sql = " AND ".join(filters)
        statement = f"""
            SELECT
                m.id,
                m.movement_type,
                i.name AS item,
                i.category,
                CASE
                    WHEN m.movement_type = 'ISSUE' AND :include_settled = 0 THEN (m.quantity - m.settled_quantity)
                    ELSE m.quantity
                END AS quantity,
                COALESCE(m.destination_department, '-') AS destination_department,
                COALESCE(m.received_by, '-') AS received_by,
                COALESCE(m.notes, '') AS notes,
                u.name AS recorded_by,
                m.moved_at
            FROM movements m
            INNER JOIN items i ON i.id = m.item_id
            INNER JOIN users u ON u.id = m.user_id
            WHERE {where_sql}
            ORDER BY m.moved_at DESC
            LIMIT :limit
        """
        params["include_settled"] = 1 if include_settled else 0

        rows = db.execute(statement, params).fetchall()
        records = []
        markdown_rows = [
            "| ID | Type | Item | Qty | Department | Received by | Recorded by | Date |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            record = dict(r)
            if record.get("moved_at"):
                record["moved_at"] = record["moved_at"].strftime("%d/%m/%Y %H:%M")
            records.append(record)
            markdown_rows.append(
                f"| {record['id']} | {record['movement_type']} | {record['item']} | {record['quantity']} | "
                f"{record['destination_department']} | {record['received_by']} | {record['recorded_by']} | {record['moved_at']} |"
            )

        return {
            "status": "success",
            "total_records": len(records),
            "markdown_table": "\n".join(markdown_rows),
            "movements": records,
        }
    except Exception as e:
        return error_response(e)
    finally:
        cleanup(db.close)


def list_write_offs(
    session_factory,
    email: str,
    query: Optional[str] = None,
    origin: Optional[str] = None,
    limit: int = 50,
) -> dict:
    db = session_factory()
    try:
        _get_user_id(db, email, action="list_write_offs")
        filters = ["1=1"]
        params = {"limit": max(1, min(limit, 200))}

        if origin and origin.strip():
            filters.append("b.origin = :origin")
            params["origin"] = origin.strip().upper()

        if query and query.strip():
            filters.append("(i.name LIKE :query OR i.category LIKE :query)")
            params["query"] = f"%{query.strip()}%"

        rows = db.execute(
            f"""
                SELECT
                    b.id,
                    b.origin,
                    i.name AS item,
                    b.quantity,
                    COALESCE(b.source_department, '-') AS source_department,
                    COALESCE(b.source_person, '-') AS source_person,
                    COALESCE(b.reason, '') AS reason,
                    u.name AS written_off_by,
                    b.written_off_at
                FROM write_offs b
                INNER JOIN items i ON i.id = b.item_id
                INNER JOIN users u ON u.id = b.user_id
                WHERE {' AND '.join(filters)}
                ORDER BY b.written_off_at DESC
                LIMIT :limit
            """,
            params,
        ).fetchall()

        records = []
        markdown_rows = [
            "| ID | Origin | Item | Qty | Department | Person | Reason | Written off by | Date |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            record = dict(r)
            if record.get("written_off_at"):
                record["written_off_at"] = record["written_off_at"].strftime("%d/%m/%Y %H:%M")
            records.append(record)
            markdown_rows.append(
                f"| {record['id']} | {record['origin']} | {record['item']} | {record['quantity']} | "
                f"{record['source_department']} | {record['source_person']} | {record['reason']} | {record['written_off_by']} | {record['written_off_at']} |"
            )

        return {
            "status": "success",
            "total_write_offs": len(records),
            "markdown_table": "\n".join(markdown_rows),
            "write_offs": records,
        }
    except Exception as e:
        return error_response(e)
    finally:
        cleanup(db.close)
