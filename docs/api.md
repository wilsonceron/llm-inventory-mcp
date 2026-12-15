# Code reference

Setup is covered in [Usage](usage.md) and the design in the [security model](security-model.md). This page inventories every tool, function, method and test in the repository.

## Public MCP tools

The MCP wrappers in `server.py` have the same names as their functions in
`inventory_core.py`. The SDK provides `ctx`. The wrapper passes the session
factory and extracted email to the core. Neither the role nor the authenticated
email is a public tool argument. All inputs below use the Python field names.

| Tool | Required business inputs | Optional filters or fields | Behavior |
|---|---|---|---|
| check_stock | None | query, include_zero_stock=false | Lists active matches with IDs, names, category, brand and balances. Returns total_models, total_units and items. |
| add_stock | name, quantity | notes | Increases stock for an existing active item. It cannot create or reactivate products. |
| remove_stock | query, quantity, at least one of destination_department or received_by | notes | Decreases physical stock and records an issue. |
| write_off | query | quantity=1, origin, department_or_person, reason | Admin only. STOCK reduces physical stock. DISTRIBUTED consumes outstanding issues without changing physical stock. Specify the origin if both are possible. |
| return_stock | query | quantity=1, department_or_person, reason | Consumes distributed units and restores physical stock. |
| list_movements | None | query, destination_or_person, movement_type, include_settled=false, limit=50 | Returns movements, total_records and markdown_table. Fully settled issues are hidden by default. |
| list_write_offs | None | query, origin, limit=50 | Returns write_offs, total_write_offs and markdown_table. |

Every write additionally requires a positive integer `item_id` and a stable
lowercase UUIDv4 `request_id`. Supply the exact catalog name in `name` for
receipts and in `query` for other writes. Quantities must be integers from 1 to 2,147,483,647.
Use the default `confirm=false` without a preview ID first. A successful
preview includes `status=preview`, `preview_id`, `expires_in` and the plan.
Confirm once with the same plan and `confirm=true`. A failed transaction may
require a new preview. Both history limits are clamped to 1–200. History
filters use SQL matching, separate from fuzzy stock search.

## Runtime modules

### server.py

- `_email` decodes and normalizes the Open WebUI email header. Missing identity
  becomes an empty string for the core to reject.
- The seven wrappers above preserve typed inputs and descriptions, apply
  `protect_tool` and delegate to the matching core functions.
- `main` wraps the MCP ASGI app with transport checks and starts Uvicorn on
  loopback port 8701 with proxy headers and access logging disabled.

### inventory_core.py

Each public operation opens a session, checks access, executes the operation
described above and closes the session. Writes also handle rollback and audit.

| Helper | Responsibility |
|---|---|
| _validate_quantity | Rejects booleans, non-integers and quantities outside the positive signed INT range. |
| _balance_after_credit | Checks the resulting receipt or return balance before preview and confirmation. |
| _event | Builds a restricted audit record. Nested number retains only positive signed 32-bit integer IDs and quantities. |
| _record_event | Inserts the selected fields with bound parameters. |
| _finish | Writes SUCCESS before commit and tracks an uncertain commit outcome. |
| _record_rejection_or_failure | Uses a separate session for REJECTED, FAILURE or UNCERTAIN. Skips successful operations and valid previews. |
| _get_user_id | Requires an active account and a permitted action. Uses only the role in users. |
| _review_request | Validates the UUID, checks prior use, binds it to the preview and reserves it upon confirmation. |
| _update_one | Requires exactly one row to be changed. |
| _change_balance | Applies a signed stock delta when the active item still has the expected balance and the result is nonnegative. |
| _settle_issue | Updates an issue only if its expected remaining units can cover the deduction. |
| _item_for_write | Matches the active item ID and exact name. |
| _filter_destination | Filters by exact department or recipient. Multiple distinct destinations require clarification. |
| _find_active_items | Loads the active catalog and delegates ranking to catalog_search.search. |

### catalog_search.py

- `_tokens` folds case and accents, handles unit aliases and removes selected
  Portuguese prepositions.
- `_score` prioritizes exact matches, recognizes capacity units and compares
  eligible alphabetic words with SequenceMatcher.
- `search` returns exact normalized names first. Otherwise each term must score
  at least 0.80. Results are ordered by total score, name and ID.

### confirmation.py

`review` expires pending entries under a lock. It issues a random preview ID
or consumes a matching user and plan once. Pending state is local to the process.

### database/connection.py

`_database_url` reads the local file with interpolation disabled and checks
required fields. Module initialization creates the SQLAlchemy engine and
SessionLocal factory. InventorySession exposes the following methods.

| Method | Responsibility |
|---|---|
| __init__ | Opens a session from the factory. |
| execute | Executes parameterized SQL and returns mappings for row-producing queries. |
| reserve_request | Inserts the user and UUID pair. Translates MySQL duplicate key error 1062 to DUPLICATE_REQUEST. |
| commit | Commits the transaction. |
| rollback | Reverts uncommitted changes. |
| close | Releases the session. |

### transport.py

`service_token` validates the local service credential format. `protect` builds
the ASGI middleware. Its nested `guarded` passes lifespan events through,
checks HTTP Host, Origin and Bearer authorization, and removes authorization
before forwarding. Nested `values` collects every occurrence of a header.
Rejected HTTP requests return 401 or 403.

### tool_errors.py

`BusinessError` carries a controlled error code. `error_response` selects a
public message from the allowlist. `protect_tool` wraps calls in `guarded`
to intercept uncaught exceptions. `cleanup` handles session cleanup errors
without logging raw exception details. Explicit validation responses may lack
a code. Treat `ambiguous` as a request for clarification.

| Codes | Client action |
|---|---|
| INVALID_QUANTITY, BALANCE_OVERFLOW | Check the integer quantity and available capacity before requesting another preview. |
| ACCESS_DENIED | Check the authenticated account and role. |
| INVALID_REQUEST_ID, INVALID_ITEM_IDENTITY, INVALID_ITEM | Correct the request or refresh the catalog. |
| EMPTY_DESTINATION, INVALID_ORIGIN | Clarify the destination or write-off origin. |
| DUPLICATE_REQUEST, UNCERTAIN | Reconcile the recorded operation before retrying. |
| BALANCE_CONFLICT, INVALID_CONFIRMATION, PREVIEW_LIMIT | Review current state and obtain a new preview when available. |
| INTERNAL_ERROR | Contact the operator without disclosing credentials. |

### test_mcp_client.py

`run` creates the authenticated local HTTP client and MCP session for an
explicit test identity. `_exercise_session` initializes the session, enumerates
tools and invokes check_stock. This manual check needs a live server.

## Offline test helpers

In `tests/support.py`, Session.__init__ delegates SQL, commit and rollback to
SQLite. Session.close keeps the fixture alive. Session.reserve_request translates
duplicate keys. InventoryCase.setUp isolates pending previews and creates a
synthetic catalog. Its session, balance, args and complete helpers provide the
adapter, inspect stock, construct requests and run preview/confirmation checks.

In `tests/test_search.py`, ids extracts sorted IDs for comparisons. In
`tests/test_inventory.py`, nested send and confirm helpers exercise preview
binding and concurrent single-use checks. The test methods below identify
each regression check.

### tests/test_inventory.py (`MovementTests`)

- `test_entry_and_duplicate` — Accepts one receipt and rejects a repeated UUID.
- `test_unknown_and_inactive` — Denies missing, unknown and disabled identities.
- `test_operator_permissions` — Allows an operator to read stock and refuses write-offs.
- `test_negative_stock_and_invalid_quantities` — Rejects zero, negative and excessive quantities without changing stock.
- `test_fuzzy_never_selects_for_write` — Rejects a fuzzy name even with a valid item ID.
- `test_confirmation_binding_expiry_and_reuse` — Checks user, request, quantity, expiry at 300 seconds and replay.
- `test_write_off` — Decrements physical stock and records one write-off.
- `test_distributed_write_off` — Settles an issue without decrementing physical stock again.
- `test_return_and_history` — Restores stock and verifies both history entries.
- `test_stale_preview` — Rejects confirmation after a balance change.
- `test_audit_failure_rolls_back` — Rolls back the stock, write-off and request key on audit failure.
- `test_ambiguous_return` — Requires clarification when two destinations qualify.
- `test_concurrent_confirmation` — Allows exactly one of eight concurrent confirmations.

### tests/test_search.py (`CatalogTests`, `RankingTests`)

- `test_accents_and_case` — Matches uppercase, accented and decomposed Unicode forms.
- `test_typo` — Finds a transposed word while retaining the capacity constraint.
- `test_units` — Recognizes compact, spaced and Portuguese capacity units.
- `test_model_and_capacity` — Distinguishes model revisions and numeric capacities.
- `test_compact_name_and_numeric_token` — Matches a compact name while keeping numeric tokens distinct.
- `test_category_and_brand` — Combines an accent-free category and brand.
- `test_no_match` — Excludes unrelated words, punctuation and preposition-only input.
- `test_inactive_and_empty_stock` — Excludes inactive items and returns zero balances only on request.
- `test_exact_priority_and_order` — Prefers normalized names and breaks ties consistently.

### tests/test_quantities.py (`QuantityTests`)

- `test_strict_mcp_annotations` checks the four public quantity annotations.
- `test_invalid_quantities_before_preview_and_confirmation` checks both phases of all five write paths.
- `test_entry_overflow_and_exact_limit` verifies the receipt boundary.
- `test_return_overflow_keeps_distribution` verifies that rejected returns preserve distributed units.
- `test_maximum_quantity_audited` checks that the largest valid quantity reaches the audit record.

## Storage and response conventions

The MySQL schema lives in `database/setup_database.sql`. The application reads
`users.role` and `users.active` before accessing inventory. Physical units live in
`items.quantity`. For an ISSUE, outstanding units equal `movements.quantity`
minus `movements.settled_quantity`. Both returns and distributed write-offs
settle issues. Only returns increase physical stock.

Movement types are RECEIPT, ISSUE, RETURN, DISPOSAL and ADJUSTMENT. The last
two are schema values without dedicated movement tools. Write-offs use
`write_offs` and may reference a movement. The pair `requests.user_id` and
`requests.request_id` identifies one committed request. The audit table
`inventory_events` stores action, result, timestamp and available identifiers.

For example, a synthetic `add_stock` preview reports `item.quantity` and
`new_balance`. A confirmed receipt reports `quantity_added` and `new_balance`.
Clients should check `status` before reading success fields. A response can
also report `not_found` when there are no units to write off.
