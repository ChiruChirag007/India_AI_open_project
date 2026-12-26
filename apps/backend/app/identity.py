from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import create_client
from supabase_auth.errors import AuthApiError
from contextvars import ContextVar
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from app.config import settings

_bearer = HTTPBearer(auto_error=False)
_mcp_user_id: ContextVar[str | None] = ContextVar("mcp_user_id", default=None)


def user_id_from_access_token(access_token: str) -> str:
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY must be configured")

    client = create_client(
        settings.supabase_url,
        settings.supabase_anon_key.get_secret_value(),
    )
    try:
        result = client.auth.get_user(access_token)
    except AuthApiError as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if result.user is None:
        raise HTTPException(status_code=401, detail="Invalid bearer token")

    return str(result.user.id)


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user_id_from_access_token(credentials.credentials)

def mcp_current_user() -> str:
    user_id = _mcp_user_id.get()
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authenticated MCP user required")
    return user_id


class MCPIdentityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        is_mcp = (
            scope["type"] == "http"
            and (path == "/mcp" or path.startswith("/mcp/"))
            and scope.get("method") != "OPTIONS"
        )
        if not is_mcp:
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        scheme, separator, access_token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not access_token:
            response = JSONResponse(
                {"detail": "Bearer token required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        try:
            user_id = await run_in_threadpool(
                user_id_from_access_token, access_token
            )
        except HTTPException as exc:
            response = JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers=exc.headers,
            )
            await response(scope, receive, send)
            return

        context_token = _mcp_user_id.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            _mcp_user_id.reset(context_token)