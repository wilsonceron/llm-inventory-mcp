# LLM Inventory MCP

Control inventory by talking to a local LLM. This is a Python **MCP server**
that exposes seven typed inventory tools over MySQL, with preview-before-write,
role checks, idempotency and a transactional audit trail — so a language model
can operate stock without being trusted blindly.

The artifact in this repository is the MCP server. The model lives on the
client side: any MCP client can connect, for example a local model served by
Ollama behind a chat interface. A web UI such as Open WebUI is only one
possible front end; it is not part of this project and was not part of the
integrated validation described below.

![Architecture](assets/architecture.png)

## Why server-side safeguards

Letting an LLM write to a stock database is risky: it can misread a product
name, invent a quantity, repeat a request, or act for the wrong user. This
server treats the model as an untrusted caller:

- **Preview, then confirm.** Every write first returns a preview with the
  exact item, quantity and projected balance, plus a single-use
  `preview_id` valid for 300 seconds. Nothing is persisted until the same
  request comes back with `confirm=true`.
- **Pre-provisioned identity and roles.** Users exist in the database with an
  `operator` or `admin` role before they can do anything. Unknown or
  inactive users are refused; nobody is auto-registered or auto-promoted.
  Only `admin` can `write_off`.
- **Exact item identity for writes.** Fuzzy, accent-insensitive search is for
  looking products up (`check_stock`). Writes require the numeric item ID
  and the exact catalog name, so a typo can find a candidate but never
  silently move the wrong product.
- **Idempotency.** Each write carries a client-generated UUIDv4
  `request_id`, stored in the same transaction as the movement. A repeated
  submission is rejected instead of double-counting stock.
- **Transactional audit.** A successful movement and its audit event commit
  together or not at all. Refusals and failures are recorded separately,
  without secrets, prompts or free text in the audit trail.
- **Loopback by default.** The server binds to `127.0.0.1:8701` and requires
  a service token. LAN deployment is a deliberate, documented exception.

## Tools

| Tool | Kind | Who |
|---|---|---|
| `check_stock` | read | operator, admin |
| `add_stock` | write (preview + confirm) | operator, admin |
| `remove_stock` | write (preview + confirm) | operator, admin |
| `write_off` | write (preview + confirm) | admin only |
| `return_stock` | write (preview + confirm) | operator, admin |
| `list_movements` | read | operator, admin |
| `list_write_offs` | read | operator, admin |

## Verification evidence

Validated end to end on 2026-12-15 with synthetic data: locked installation
on Python 3.14.11, 27/27 offline tests, an isolated MySQL 8.0.46 test
instance, all seven tools over Streamable HTTP with real persistence, live
refusals (unknown user, operator write-off, missing token returning HTTP
401, insufficient stock, repeated confirmation), and a local model (Ollama,
`gpt-oss:20b`) driving typo-tolerant lookup, preview without persisting
(balance held at 12) and confirmed entry (balance 15), checked directly in
MySQL.

**Open WebUI was not validated** — identity forwarding and human approval in
that UI remain untested; the validation used a temporary client between
Ollama and MCP. See [Usage](usage.md) to run it and the
[security model](security-model.md) for what each control does and does not
guarantee.
