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

![Architecture](docs/assets/architecture.png)

Documentation site: https://wilsonceron.github.io/llm-inventory-mcp/ ·
[Code reference](docs/api.md) · [MySQL schema](database/setup_database.sql)

## The problem

Letting an LLM write to a stock database is risky: it can misread a product
name, invent a quantity, repeat a request, or act for the wrong user. This
server treats the model as an untrusted caller and puts the safeguards on the
server side:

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

Quantities must be strict integers from 1 to 2,147,483,647, validated on the
server regardless of what the model sends. Stock never goes negative, and
conditional updates detect a balance that changed between preview and
confirmation.

## Run the offline tests first

From the checkout root, with no database, credentials or third-party
packages:

```sh
python -B -S -m unittest discover -s tests -t . -v
```

The suite (27 tests) uses synthetic SQLite data: fuzzy search and accent
folding, preview/confirmation binding and expiry, role checks, unknown-user
refusal, negative-stock refusal, write-offs, returns, duplicate requests,
audit rollback and strict quantity validation.

## Set up a private demonstration

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). Run from an editable
checkout so the server and the smoke client read the same root `.env`.

```sh
uv lock --check
uv sync --locked --extra client
umask 077
test -e .env || cp .env.example .env
```

Fill `.env` locally; never commit it. Keep the service token separate from
the database password.

| Setting | Value to supply |
|---|---|
| `DB_HOST` | MySQL host reachable from the server |
| `DB_NAME` | Existing database selected for this demonstration |
| `DB_USER` | Dedicated runtime account with limited privileges |
| `DB_PASSWORD` | Password for that account |
| `MCP_SERVICE_TOKEN` | URL-safe token from at least 32 random bytes (43+ characters) |

Have an administrator select the target database before running
`database/setup_database.sql`. It creates the six missing tables only
(`users`, `items`, `movements`, `write_offs`, `requests`,
`inventory_events`); it does not drop anything, create accounts or seed
data. Provision active users with explicit roles and active catalog items
before testing — the catalog is deliberately not auto-created from model
output.

Start the server in one terminal:

```sh
uv run --locked --extra client inventory
```

In a second terminal, run the smoke client with a synthetic provisioned
account. It initializes MCP over Streamable HTTP, lists the tools and looks
up stock:

```sh
uv run --locked --extra client python test_mcp_client.py --email operator@example.invalid
```

## Connect an MCP client

Point a trusted MCP client at `http://127.0.0.1:8701/mcp` (Streamable HTTP),
send the service token as Bearer authorization, and derive the
`X-OpenWebUI-User-Email` identity header from the authenticated session —
never from user-supplied input. Only the trusted backend should hold the
token: anyone holding it can assert a provisioned identity. Keep it out of
the model context and out of browsers.

Client and server must share a loopback network namespace. LAN deployment is
outside the default setup and requires token authentication, verified TLS,
restricted access and deliberate Host/Origin configuration, with the
plaintext backend kept on loopback behind a trusted proxy.

A typical exchange, with synthetic data:

> **User:** Add 3 units of Test Notebook. Show me the preview first.
>
> **Model:** Preview — Test Notebook, current 12, added 3, new balance 15.
> The change will be applied if you confirm. Do you want to proceed?
>
> **User:** I confirm the addition of 3 units of Test Notebook.
>
> **Model:** 3 units of Test Notebook added. New balance: 15 units.

The balance stays at 12 until confirmation. Cancelling is simply making no
further call.

## Security model

See the [security model page](docs/security-model.md) for the full design:
identity and roles, preview/confirmation binding, idempotency, audit,
transport authentication, controlled error messages, and what each control
does **not** guarantee. In particular, two model calls alone cannot prove
human consent — the client must gate confirmation on a real human approval.

## Verification evidence

Validated end to end on 2026-12-15 with synthetic data:

- Locked installation (`uv lock`, `uv sync --locked --extra client`) on
  Python 3.14.11; 27/27 offline tests passing.
- Isolated MySQL 8.0.46 test instance; schema applied from
  `database/setup_database.sql`; synthetic `operator`/`admin` users and items.
- MCP server on loopback; all seven tools exercised over Streamable HTTP
  with real persistence: stock lookup with a typo (`Notebok`) found the
  intended item, entry/issue/return/write-off moved the balance as expected,
  and history tools returned the recorded movements.
- Refusals verified live: unknown user and operator attempting `write_off`
  received `ACCESS_DENIED`; a request without the service token received
  HTTP 401; insufficient stock and repeated confirmation were rejected;
  a preview left the balance unchanged.
- A local model (Ollama, `gpt-oss:20b`) drove the flow in natural language
  through a temporary MCP client: typo-tolerant lookup, preview without
  persisting (balance held at 12), then explicit confirmation persisting
  the entry (balance 15), confirmed directly in MySQL. Audit records showed
  5 successes and 3 refusals for the exercised operations.

## Limitations

- **Open WebUI was not validated.** Identity forwarding and human approval
  in that UI remain untested; the validation used a temporary client
  between Ollama and MCP. Any MCP client should work, but only the tested
  path is claimed.
- Single server process: pending previews live in memory (300 s, single-use,
  1,024-entry limit) and are lost on restart.
- Conditional updates detect a changed balance, but a balance that changes
  and returns to its previous value between preview and confirmation can
  evade the check.
- Negative audit outcomes are recorded on a best-effort basis; a complete
  database outage can prevent those records. Successful movements cannot
  commit without their audit event.
- No automatic migration from earlier schemas; the English schema and tool
  names require updated clients and a fresh database.
- Concurrent MySQL write load, disaster recovery and production deployment
  were not tested. This is a proof of concept with production-minded
  safeguards, not a production system.

## License

MIT — see [LICENSE](LICENSE).
