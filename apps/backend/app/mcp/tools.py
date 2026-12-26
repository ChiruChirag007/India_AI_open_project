from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

from app.commerce import service
from app.commerce.catalog import get_restaurant_menu, search_for_profile

# ---------- Output models ----------
class RestaurantResult(BaseModel):
    restaurant_id: str
    name: str
    is_open: bool
    min_price_paise: int
    eta_minutes: int | None = None

class SearchResult(BaseModel):
    restaurants: list[RestaurantResult]

class DishResult(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str] | None
    price_paise: int
    prep_minutes: int
    available: bool
    spice_level: int | None = None
    rating: float | None = None

class MenuResult(BaseModel):
    restaurant_id: str
    dishes: list[DishResult]

class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price_paise: int
    subtotal_paise: int

class CartResult(BaseModel):
    items: list[CartLine]
    total_paise: int

class PreviewResult(CartResult):
    confirmation_id: UUID
    expires_at: datetime

class OrderResult(BaseModel):
    id: UUID
    restaurant_id: str
    status: str
    created_at: datetime
    items: list[CartLine]
    total_paise: int

class OrderEvent(BaseModel):
    status: str
    created_at: datetime

class TrackingResult(BaseModel):
    id: UUID
    restaurant_id: str
    status: str
    total_paise: int
    created_at: datetime
    events: list[OrderEvent]

class CancelResult(BaseModel):
    order_id: UUID
    status: str

# ---------- Register the eight MCP tools ----------
def register_tools(server: FastMCP,current_user: Callable[[], str],) -> None:
    @server.tool()
    def search_restaurants(
        cuisine: str | None = None,
        max_price: int | None = Field(default=None, gt=0),
        min_rating: float = Field(default=0, ge=0, le=5),
        max_eta: int | None = Field(default=None, gt=0),
        lat: float | None = Field(default=None, ge=-90, le=90),
        lng: float | None = Field(default=None, ge=-180, le=180),
    ) -> SearchResult:
        """
        Find restaurants matching the user's food preferences.
        max_price is in rupees. ETA requires delivery coordinates.
        """
        profile = service.get_profile(current_user())
        return SearchResult.model_validate(search_for_profile(
            profile, cuisine=cuisine, max_price=max_price,
            min_rating=min_rating, max_eta=max_eta, lat=lat, lng=lng,
        ))

    @server.tool()
    def get_menu(restaurant_id: str) -> MenuResult:
        """Get the menu of a restaurant."""
        return MenuResult.model_validate(get_restaurant_menu(restaurant_id))

    @server.tool()
    def add_to_cart(dish_id : str,quantity : int = Field(default=1,gt=0)) -> CartResult:
        """Add an eligible dish to the current user's cart."""
        result = service.add_item(current_user(),dish_id,quantity)
        return CartResult.model_validate(result)

    @server.tool()
    def view_cart() -> CartResult:
        """Show the current cart and total."""
        return CartResult.model_validate(service.get_cart(current_user()))

    @server.tool()
    def preview_order() -> PreviewResult:
        """
        Preview the cart before placing an order.
        Returns a confirmation ID with an expiry time.
        """
        result = service.create_preview(current_user())
        return PreviewResult.model_validate(result)

    @server.tool()
    def place_order(
        confirmation_id: UUID,
        confirmed: bool = False,
        high_total_reconfirmed: bool = False,
    ) -> OrderResult:
        """
        Place a previously previewed order.
        Obtain explicit user confirmation first.
        Totals above ₹2,000 require renewed confirmation.
        """
        result = service.submit_order(
            current_user(),
            str(confirmation_id),
            confirmed=confirmed,
            high_total_reconfirmed=high_total_reconfirmed,
        )
        return OrderResult.model_validate(result)

    @server.tool()
    def track_order(order_id : UUID) -> TrackingResult:
        """Get the current status of an order."""
        result = service.track_order(current_user(),order_id,)
        return TrackingResult.model_validate(result)

    @server.tool()
    def cancel_order(order_id: UUID) -> CancelResult:
        """Cancel an order when cancellation is allowed."""
        result = service.cancel_order(current_user(),order_id,)
        return CancelResult.model_validate(result)
