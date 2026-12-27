"""Authenticated shared-cart routes for group orders."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.commerce import group_orders as service
from app.commerce.domain import CommerceError
from app.identity import current_user

router = APIRouter(prefix="/api/group-orders", tags=["group orders"])


class JoinRequest(BaseModel):
    invite_token: str = Field(min_length=1, max_length=128)


class AddItemRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=50)
    quantity: int = Field(default=1, ge=1, le=99)


class QuantityRequest(BaseModel):
    quantity: int = Field(ge=0, le=99)


class PlaceGroupOrderRequest(BaseModel):
    confirmation_id: UUID
    confirmed: bool = False
    high_total_reconfirmed: bool = False


def call_service(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except CommerceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("")
def create(user_id: str = Depends(current_user)):
    return call_service(service.create_group_order, user_id)


@router.post("/join")
def join(request: JoinRequest, user_id: str = Depends(current_user)):
    return call_service(service.join_group_order, user_id, request.invite_token)


@router.get("/{group_id}")
def get_group(group_id: UUID, user_id: str = Depends(current_user)):
    return call_service(service.get_group_order, user_id, group_id)


@router.post("/{group_id}/items")
def add_item(group_id: UUID, request: AddItemRequest, user_id: str = Depends(current_user)):
    return call_service(
        service.add_group_item, user_id, group_id, request.dish_id, request.quantity,
    )


@router.patch("/{group_id}/items/{dish_id}")
def set_item_quantity(group_id: UUID, dish_id: str, request: QuantityRequest,
                      user_id: str = Depends(current_user)):
    return call_service(
        service.set_group_item_quantity, user_id, group_id, dish_id, request.quantity,
    )


@router.post("/{group_id}/preview")
def preview(group_id: UUID, user_id: str = Depends(current_user)):
    return call_service(service.create_group_preview, user_id, group_id)


@router.post("/{group_id}/place")
def place(group_id: UUID, request: PlaceGroupOrderRequest,
          user_id: str = Depends(current_user)):
    return call_service(
        service.place_group_order, user_id, group_id, str(request.confirmation_id),
        confirmed=request.confirmed,
        high_total_reconfirmed=request.high_total_reconfirmed,
    )
