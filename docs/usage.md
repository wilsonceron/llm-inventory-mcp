# Usage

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

## A typical exchange

All examples are synthetic. An operator can use every tool except
`write_off`; an administrator can use all seven.

1. Ask “Which 8 GB memory modules are available?” Lookup folds accents,
   tolerates typos and ranks word matches with a 0.80 minimum score per
   term, while keeping model codes and capacities distinct (`8GB` never
   matches `18GB`, `DDR4` never matches `DDR5`).
2. For a write, the trusted client generates a lowercase UUIDv4
   `request_id` and keeps it for the whole logical request. The item ID and
   exact catalog name must match an active entry. A synthetic preview call
   to `remove_stock` looks like this:

```json
{
  "request_id": "d6619661-3d6a-43bd-b888-d294ab25dbfb",
  "item_id": 42,
  "query": "Memory DDR4 8GB",
  "quantity": 2,
  "destination_department": "Demo Department",
  "confirm": false
}
```

3. Show the exact item, destination, quantity and projected balance.
   Cancelling is making no further call. After explicit human approval,
   repeat the same arguments with `confirm=true` and the returned
   `preview_id`. The client must enforce human approval — two model calls
   alone cannot prove consent.
4. Check `list_movements` or `list_write_offs`. If an outcome is uncertain,
   reconcile history and audit records before attempting another write.
   Never generate a new UUID just to bypass a duplicate rejection.

In natural language, with a local model:

> **User:** Add 3 units of Test Notebook. Show me the preview first.
>
> **Model:** Preview — Test Notebook, current 12, added 3, new balance 15.
> The change will be applied if you confirm. Do you want to proceed?
>
> **User:** I confirm the addition of 3 units of Test Notebook.
>
> **Model:** 3 units of Test Notebook added. New balance: 15 units.

The balance stays at 12 until confirmation.
