"""Attach the MCP transport to a FastAPI application."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP


def mount_mcp(app: FastAPI, server: FastMCP) -> None:
    """Mount once during app construction, before the application starts."""
    transport = server.streamable_http_app()
    previous_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        async with previous_lifespan(application) as state:
            async with server.session_manager.run():
                yield state

    app.router.lifespan_context = lifespan
    # The SDK app owns /mcp. Mount after the application's other routes.
    app.mount("/", transport, name="mcp-transport")
