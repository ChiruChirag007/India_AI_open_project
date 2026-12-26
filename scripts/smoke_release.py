"""Non-mutating release checks. Optional MCP authentication uses TWIGGY_TEST_TOKEN."""

import argparse
import asyncio
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}


def origin(value):
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
        raise argparse.ArgumentTypeError("Use an HTTP(S) origin without credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise argparse.ArgumentTypeError("Use an origin without a path or query")
    return value.rstrip("/")


def check(label, url, expected, *, method="GET", health=False):
    request = Request(url, method=method)
    try:
        try:
            with urlopen(request, timeout=15) as response:
                status = response.status
                body = response.read(4096) if health else b""
        except HTTPError as exc:
            status, body = exc.code, b""
        ok = status == expected
        if health and ok:
            ok = json.loads(body).get("status") == "ok"
        print(f"{'PASS' if ok else 'FAIL'} {label} (HTTP {status})")
        return ok
    except (URLError, OSError, ValueError) as exc:
        print(f"FAIL {label} ({type(exc).__name__})")
        return False


async def check_mcp(base, token):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    try:
        async with streamablehttp_client(base + "/mcp", headers={"Authorization": f"Bearer {token}"}) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                result = await session.list_tools()
                names = {tool.name for tool in result.tools}
                ok = TOOLS <= names
                print(f"{'PASS' if ok else 'FAIL'} authenticated MCP tool list")
                return ok
    except Exception as exc:
        # Provider exception strings can contain request details.
        print(f"FAIL authenticated MCP ({type(exc).__name__})")
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=origin, default="http://127.0.0.1:8000")
    parser.add_argument("--web", type=origin, help="Also check the web app and its API proxy")
    parser.add_argument("--mcp", action="store_true", help="List tools using TWIGGY_TEST_TOKEN")
    args = parser.parse_args()
    if args.mcp and not os.environ.get("TWIGGY_TEST_TOKEN"):
        parser.error("--mcp requires TWIGGY_TEST_TOKEN in the environment")
    results = [
        check("backend health", args.backend + "/health", 200, health=True),
        check("orders require authentication", args.backend + "/api/orders", 401),
        check("MCP requires authentication", args.backend + "/mcp", 401, method="POST"),
    ]
    if args.web:
        results.extend([
            check("web home", args.web + "/", 200),
            check("web API proxy requires authentication", args.web + "/api/orders", 401),
        ])
    if args.mcp:
        results.append(asyncio.run(check_mcp(args.backend, os.environ["TWIGGY_TEST_TOKEN"])))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
