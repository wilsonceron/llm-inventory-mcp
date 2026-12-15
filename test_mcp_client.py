import argparse
import asyncio
from urllib.parse import quote

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from transport import service_token


async def run(email: str):
    url = "http://127.0.0.1:8701/mcp"
    headers = {
        "Authorization": f"Bearer {service_token()}",
        "X-OpenWebUI-User-Email": quote(email, safe="@"),
    }
    async with httpx2.AsyncClient(headers=headers, trust_env=False) as client:
        async with streamable_http_client(url, http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await _exercise_session(session)


async def _exercise_session(session: ClientSession):
    init_res = await session.initialize()
    print("Server initialized:", getattr(init_res, "serverInfo", init_res))

    tools_res = await session.list_tools()
    print("\nAvailable tools:")
    for t in tools_res.tools:
        schema = getattr(t, "input_schema", getattr(t, "inputSchema", None))
        print(f"  - {t.name}: {t.description}")
        print(f"    schema: {schema}")

    print("\nCalling check_stock...")
    result = await session.call_tool(
        "check_stock",
        arguments={"query": "Notebook"},
    )
    is_err = getattr(result, "is_error", getattr(result, "isError", None))
    print("Result is_error:", is_err)
    for item in result.content:
        print("Content:", getattr(item, "text", item))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    asyncio.run(run(parser.parse_args().email))
