#!/usr/bin/env python3
import inventory_core as core
import uvicorn
from typing import Optional
from urllib.parse import unquote
from mcp.server.mcpserver import Context, MCPServer
from database.connection import InventorySession
from transport import protect
from tool_errors import protect_tool
from pydantic import StrictBool, StrictInt

mcp = MCPServer("inventory-mcp")


def _email(ctx: Optional[Context]) -> str:
    req = getattr(getattr(ctx, "request_context", None), "request", None)
    headers = getattr(req, "headers", {})
    return unquote(headers.get("x-openwebui-user-email", "")).strip().lower()


@mcp.tool()
@protect_tool
def check_stock(
    query: Optional[str] = None,
    include_zero_stock: bool = False,
    ctx: Context = None,
) -> dict:
    """Check current physical stock.
    """
    return core.check_stock(
        InventorySession, _email(ctx),
        query=query,
        include_zero_stock=include_zero_stock,
    )


@mcp.tool()
@protect_tool
def add_stock(
    request_id: str,
    item_id: StrictInt,
    name: str,
    quantity: StrictInt,
    notes: Optional[str] = None,
    confirm: StrictBool = False,
    preview_id: Optional[str] = None,
    ctx: Context = None,
) -> dict:
    """Add units to an existing active item.
    Use the ID and exact name from check_stock(include_zero_stock=true).
    Reuse the client UUIDv4 request_id for every attempt. Show the preview.
    Only after explicit approval repeat the same arguments with confirm=true
    and the returned preview_id.
    """
    return core.add_stock(
        InventorySession, _email(ctx),
        request_id=request_id,
        item_id=item_id,
        name=name,
        quantity=quantity,
        notes=notes,
        confirm=confirm,
        preview_id=preview_id,
    )


@mcp.tool()
@protect_tool
def remove_stock(
    request_id: str,
    item_id: StrictInt,
    query: str,
    quantity: StrictInt,
    destination_department: Optional[str] = None,
    received_by: Optional[str] = None,
    notes: Optional[str] = None,
    confirm: StrictBool = False,
    preview_id: Optional[str] = None,
    ctx: Context = None,
) -> dict:
    """Issue stock to a department, recipient or both.
    Use the ID and exact name from check_stock(include_zero_stock=true).
    Reuse the client UUIDv4 request_id for every attempt. Show the preview.
    Only after explicit approval repeat the same arguments with confirm=true
    and the returned preview_id.
    """
    return core.remove_stock(
        InventorySession, _email(ctx),
        request_id=request_id,
        item_id=item_id,
        query=query,
        quantity=quantity,
        destination_department=destination_department,
        received_by=received_by,
        notes=notes,
        confirm=confirm,
        preview_id=preview_id,
    )


@mcp.tool()
@protect_tool
def write_off(
    request_id: str,
    item_id: StrictInt,
    query: str,
    quantity: StrictInt = 1,
    origin: Optional[str] = None,
    department_or_person: Optional[str] = None,
    reason: Optional[str] = None,
    confirm: StrictBool = False,
    preview_id: Optional[str] = None,
    ctx: Context = None,
) -> dict:
    """Permanently write off units from STOCK or DISTRIBUTED inventory. Admin only.
    Use the ID and exact name from check_stock(include_zero_stock=true).
    Reuse the client UUIDv4 request_id for every attempt. Show the preview.
    Only after explicit approval repeat the same arguments with confirm=true
    and the returned preview_id.
    """
    return core.write_off(
        InventorySession, _email(ctx),
        request_id=request_id,
        item_id=item_id,
        query=query,
        quantity=quantity,
        origin=origin,
        department_or_person=department_or_person,
        reason=reason,
        confirm=confirm,
        preview_id=preview_id,
    )


@mcp.tool()
@protect_tool
def return_stock(
    request_id: str,
    item_id: StrictInt,
    query: str,
    quantity: StrictInt = 1,
    department_or_person: Optional[str] = None,
    reason: Optional[str] = None,
    confirm: StrictBool = False,
    preview_id: Optional[str] = None,
    ctx: Context = None,
) -> dict:
    """Return outstanding distributed units to stock.
    Use the ID and exact name from check_stock(include_zero_stock=true).
    Reuse the client UUIDv4 request_id for every attempt. Show the preview.
    Only after explicit approval repeat the same arguments with confirm=true
    and the returned preview_id.
    """
    return core.return_stock(
        InventorySession, _email(ctx),
        request_id=request_id,
        item_id=item_id,
        query=query,
        quantity=quantity,
        department_or_person=department_or_person,
        reason=reason,
        confirm=confirm,
        preview_id=preview_id,
    )


@mcp.tool()
@protect_tool
def list_movements(
    query: Optional[str] = None,
    destination_or_person: Optional[str] = None,
    movement_type: Optional[str] = None,
    include_settled: bool = False,
    limit: int = 50,
    ctx: Context = None,
) -> dict:
    """List movements and include a Markdown table with the recorded user.
    """
    return core.list_movements(
        InventorySession, _email(ctx),
        query=query,
        destination_or_person=destination_or_person,
        movement_type=movement_type,
        include_settled=include_settled,
        limit=limit,
    )


@mcp.tool()
@protect_tool
def list_write_offs(
    query: Optional[str] = None,
    origin: Optional[str] = None,
    limit: int = 50,
    ctx: Context = None,
) -> dict:
    """List write-offs and include a Markdown table with the responsible user.
    """
    return core.list_write_offs(
        InventorySession, _email(ctx),
        query=query,
        origin=origin,
        limit=limit,
    )


def main() -> None:
    app = protect(mcp.streamable_http_app())
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8701,
        proxy_headers=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
