"""Cart and order HTTP routes, mounted with the application's user context."""

from collections.abc import Callable
import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.commerce import service
from app.commerce.domain import CommerceError

TRACKING_INTERVAL_SECONDS = 5


class AddItemRequest(BaseModel):
    dish_id: str = Field(min_length=1)
    quantity: int = Field(default=1, gt=0)


class QuantityRequest(BaseModel):
    quantity: int = Field(ge=0)


class PlaceOrderRequest(BaseModel):
    confirmation_id: UUID
    confirmed: bool = False
    high_total_reconfirmed: bool = False


def call_service(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except CommerceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def commerce_router(user_dependency: Callable) -> APIRouter:
    """Build routes using a user ID supplied by the existing app context."""
    router = APIRouter(prefix="/api", tags=["commerce"])
    current_user = Depends(user_dependency)

    @router.post("/cart/items")
    def add_item(request: AddItemRequest, user_id= current_user):
        return call_service(service.add_item, user_id, request.dish_id, request.quantity)

    @router.get("/cart")
    def get_cart(user_id= current_user):
        return call_service(service.get_cart, user_id)

    @router.patch("/cart/items/{dish_id}")
    def set_quantity(dish_id: str, request: QuantityRequest, user_id= current_user):
        return call_service(service.set_quantity, user_id, dish_id, request.quantity)

    @router.post("/orders/preview")
    def preview(user_id= current_user):
        return call_service(service.create_preview, user_id)

    @router.post("/orders", status_code=201)
    def place(request: PlaceOrderRequest, user_id= current_user):
        return call_service(
            service.submit_order, user_id, str(request.confirmation_id),
            confirmed=request.confirmed,
            high_total_reconfirmed=request.high_total_reconfirmed,
        )

    @router.get("/orders")
    def order_history(limit: int = Query(default=20, ge=1, le=100),
                      offset: int = Query(default=0, ge=0), user_id= current_user):
        return call_service(service.list_orders, user_id, limit=limit, offset=offset)

    @router.get("/orders/{order_id}")
    def track(order_id: UUID, user_id= current_user):
        return call_service(service.track_order, user_id, order_id)

    @router.get("/orders/{order_id}/events")
    async def order_events(order_id: UUID, user_id= current_user):
        # Validate ownership before opening the stream.
        try:
            initial = await asyncio.to_thread(service.track_order, user_id, order_id)
        except CommerceError as exc:
            raise HTTPException(status_code=404, detail="Order not found") from exc

        async def stream():
            order = initial
            last_status = None
            # Bound stream lifetime so reconnects revalidate authentication.
            for _ in range(36):
                status = order["status"]
                if status != last_status:
                    payload = {"order_id": str(order_id), "status": status,
                               "events": order.get("events", [])}
                    yield "data: " + json.dumps(payload, default=str) + "\n\n"
                    last_status = status
                else:
                    yield ": keep-alive\n\n"
                if status in {"DELIVERED", "CANCELLED"}:
                    return
                await asyncio.sleep(TRACKING_INTERVAL_SECONDS)
                try:
                    order = await asyncio.to_thread(service.track_order, user_id, order_id)
                except CommerceError:
                    yield 'event: unavailable\ndata: {}\n\n'
                    return

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @router.post("/orders/{order_id}/cancel")
    def cancel(order_id: UUID, user_id= current_user):
        return call_service(service.cancel_order, user_id, order_id)

    return router
