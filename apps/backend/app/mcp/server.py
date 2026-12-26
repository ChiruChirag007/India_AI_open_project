from collections.abc import Callable
from mcp.server.fastmcp import FastMCP
from app.mcp.tools import register_tools

def build_server(current_user: Callable[[], str]) -> FastMCP:
    server=FastMCP(
        name = "Twiggy Genie",
        instructions=(
            "Search restaurants, inspect menus, manage carts, "
            "preview orders and track deliveries. "
            "Show the order preview and obtain user confirmation "
            "before placing an order."
        ),
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
    )
    
    register_tools(server,current_user)
    return server