from collections.abc import Callable
from fastapi import FastAPI
from app.api.catalog import router as catalog_router
from app.api.eval import router as eval_router
from app.api.commerce import commerce_router
from app.mcp.server import build_server
from app.mcp.integration import mount_mcp
from app.api.chat import chat_router
from app.api.account import router as account_router
from app.api.group_orders import router as group_orders_router
from app.api.recommendations import router as recommendations_router
from app.identity import MCPIdentityMiddleware, mcp_current_user

def create_app(current_user: Callable) -> FastAPI:
    app = FastAPI(
        title="Twiggy Genie API",
        version="0.1.0",
    )
    app.add_middleware(MCPIdentityMiddleware)
    app.include_router(catalog_router)
    app.include_router(eval_router)
    app.include_router(account_router)
    app.include_router(group_orders_router)
    app.include_router(recommendations_router)
    app.include_router(commerce_router(current_user))
    app.include_router(chat_router(current_user))

    @app.get("/health")
    def health():
        return {"status": "ok"}
    server = build_server(mcp_current_user)
    # Mount last because the transport handles /mcp.
    mount_mcp(app, server)

    return app
