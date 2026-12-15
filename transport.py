import hmac
import re
from pathlib import Path
from dotenv import dotenv_values


def service_token() -> str:
    config = dotenv_values(Path(__file__).with_name(".env"), interpolate=False)
    token = config.get("MCP_SERVICE_TOKEN") or ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,}", token):
        raise RuntimeError("Invalid MCP_SERVICE_TOKEN")
    return token


def protect(app):
    expected = b"Bearer " + service_token().encode("ascii")

    async def guarded(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)

        def values(name):
            return [v for k, v in scope["headers"] if k.lower() == name]

        auth = values(b"authorization")
        if (values(b"host") != [b"127.0.0.1:8701"]
                or values(b"origin") not in ([], [b"http://127.0.0.1:8701"])):
            status, headers = 403, []
        elif len(auth) != 1 or not hmac.compare_digest(auth[0], expected):
            status, headers = 401, [(b"www-authenticate", b"Bearer")]
        else:
            clean = [(k, v) for k, v in scope["headers"] if k.lower() != b"authorization"]
            return await app({**scope, "headers": clean}, receive, send)
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    return guarded
