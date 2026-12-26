import asyncio
import json
from collections.abc import Callable
from contextlib import suppress
from uuid import UUID, uuid4
from typing import Literal
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from app.agent.genie import run_genie

class ChatRequest(BaseModel):
    reply_language: Literal["english", "hinglish"] | None = None
    ui_action: bool = False
    message: str = Field(
        min_length=1,
        max_length=4000,
    )
    session_id: UUID = Field(
        default_factory=uuid4,
    )

def chat_router(user_dependency: Callable) -> APIRouter:
    router = APIRouter(prefix="/api",tags=["Genie"],)
    current_user = Depends(user_dependency)
    @router.post("/chat")
    async def chat(request: ChatRequest,user_id=current_user,):
        async def stream():
            session_id = str(request.session_id)

            yield (
                "data: "
                + json.dumps({
                    "type": "session",
                    "session_id": session_id,
                })
                + "\n\n"
            )

            queue = asyncio.Queue(maxsize=64)

            async def produce():
                try:
                    async for event in run_genie(
                        user_id=str(user_id), session_id=session_id, message=request.message,
                        ui_action=request.ui_action,
                        reply_language=request.reply_language,
                    ):
                        await queue.put(event)
                except Exception:
                    await queue.put({"type": "error", "message": "Chat could not finish. Check your cart."})
                await queue.put(None)

            producer = asyncio.create_task(produce())
            try:
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    if event is None:
                        break
                    yield "data: " + json.dumps(event, default=str) + "\n\n"
            finally:
                producer.cancel()
                with suppress(asyncio.CancelledError):
                    await producer

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return router
