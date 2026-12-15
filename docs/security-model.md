# Security model

The model is treated as an untrusted caller. Every safeguard below is
enforced on the server side, regardless of what the client or the model
sends.

## Identity and roles

- Users are **pre-provisioned** in the `users` table with an explicit role
  (`operator` or `admin`) and an active flag. There is no auto-registration,
  no default identity and no automatic promotion.
- Identity arrives in the `X-OpenWebUI-User-Email` header, set by the
  trusted backend from the authenticated session. The role always comes
  from the database, never from headers or tool arguments.
- Unknown, inactive or malformed identities are refused with a generic
  `ACCESS_DENIED`, without revealing whether the account exists.
- `operator` can read stock and history and record entries, issues and
  returns. `write_off` is `admin`-only.

## Transport

- The server binds to `127.0.0.1:8701` only. Direct LAN exposure is
  disabled by default.
- A mandatory service token (Bearer, at least 32 random bytes) authenticates
  the client application. Missing, wrong or duplicated credentials are
  rejected (HTTP 401); unexpected `Host`/`Origin` values are rejected
  (HTTP 403). The token is stripped before requests reach the tools.
- The token authenticates the application, not the person: individual
  identity still depends on the trusted backend asserting it correctly.
  Anyone holding the token can assert a provisioned identity, so it must
  stay out of browsers and out of the model context.
- LAN deployment requires token authentication, verified TLS, restricted
  access and deliberate Host/Origin configuration, with the plaintext
  backend kept on loopback behind a trusted proxy.

## Preview and confirmation

- Read tools and write tools are distinct. Every write first returns a
  preview (exact item, quantity, current and projected balance,
  origin/destination) with a single-use `preview_id` valid for 300 seconds.
  A preview persists nothing.
- Confirmation must repeat the same user, `request_id` and operation
  parameters; changed quantity, item, destination or balance, an expired,
  reused or foreign preview, or a revoked permission are all refused.
- Pending previews are capped at 1,024 per process and lost on restart;
  run a single server process.
- **Limit:** the server can require two explicit calls, but it cannot prove
  a human approved the second one. The client must gate confirmation on a
  real human approval in its interface.

## Integrity

- Quantities are strict integers from 1 to 2,147,483,647, validated in the
  core even if a client bypasses MCP argument validation. Booleans,
  fractional values and overflow of the resulting balance are refused.
- Writes require the numeric item ID **and** the exact catalog name of an
  active item. Products are never auto-created, reactivated or renamed from
  model output; the catalog is provisioned by an administrator. Fuzzy
  search is confined to lookup.
- Stock never goes negative. Conditional atomic updates require the balance
  seen at preview time, so concurrent writes conflict instead of silently
  overdrawing. A balance that changes and returns to its previous value
  between preview and confirmation can evade this check.
- Each write carries a client-generated UUIDv4 `request_id`, unique per
  user and stored in the same transaction as the movement. Replays are
  rejected as duplicates; a rolled-back attempt frees the key. This only
  works if the trusted client preserves the UUID across retries of the same
  logical request.

## Audit

- `inventory_events` records who, which item, quantity, operation,
  write-off origin, timestamp, `request_id` and result (`SUCCESS`,
  `REJECTED`, `FAILURE`, `UNCERTAIN` for a commit whose outcome cannot be
  confirmed).
- A successful movement cannot commit without its audit event; if the
  audit insert fails, balance, movement and idempotency key roll back.
- Refusals and failures are recorded in a separate session on a
  best-effort basis; a complete database outage can prevent those records.
- The audit trail is allowlisted: no passwords, tokens, headers, e-mails,
  prompts, model responses, preview IDs or free-text reasons are stored in
  it. Free-text operational fields elsewhere may still contain sensitive
  data if operators put it there.

## Errors and credentials

- Tool errors come from a fixed allowlist of codes and messages
  (`ACCESS_DENIED`, `DUPLICATE_REQUEST`, `BALANCE_CONFLICT`, `UNCERTAIN`,
  `INTERNAL_ERROR`, …). Raw exception text — SQL, connection details, file
  paths — never reaches the client or the model context. An `UNCERTAIN`
  result tells the client to reconcile history before retrying, so the
  model does not blindly repeat a movement that may have committed.
- Configuration comes only from a local `.env` file excluded by
  `.gitignore`, with `.env.example` holding empty placeholders. There is no
  default database password, and the schema script contains no user
  creation, grants, destructive statements or real rows.

## What is not claimed

- Open WebUI identity forwarding and human approval in that UI were **not
  validated**; the integrated test used a temporary client between a local
  Ollama model and MCP.
- Concurrent MySQL write load, disaster recovery and production deployment
  were not tested. This is a proof of concept with production-minded
  safeguards, not a production system.
