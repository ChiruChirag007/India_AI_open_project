"""Transactional commerce operations for a caller-supplied user identity.

The caller must supply the identity from its established application context.
This module does not expose HTTP routes or manage login.
"""

from datetime import datetime, timedelta, timezone
from dataclasses import replace

from app.commerce.catalog import dish_from_row, restaurant_from_row
from app.commerce.domain import (
    Cart, CommerceError, Preview, Profile, add_to_cart, can_cancel, place_order,
    preview_order, simulated_status, view_cart, check_dish,
)
from app.config import settings
from app.telemetry import measure_io


def connect():
    import psycopg
    from psycopg.rows import dict_row

    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured")
    with measure_io("connect"):
        return psycopg.connect(settings.database_url.get_secret_value(), row_factory=dict_row)


def now():
    return datetime.now(timezone.utc)


def get_profile(user_id) -> Profile:
    """Load the commerce preferences for an established application user."""
    with connect() as db:
        row = db.execute(
            "select city, diet, allergens from public.profiles where user_id = %s",
            (user_id,),
        ).fetchone()
        if not row:
            raise CommerceError("Profile not found")
        return Profile(row["city"], row["diet"], tuple(row["allergens"]))


def load_cart(db, user_id):
    # Serialize changes to the cart for this user within the transaction.
    row = db.execute(
        "select * from public.profiles where user_id = %s for update", (user_id,)
    ).fetchone()
    if not row:
        raise CommerceError("Profile not found")
    profile = Profile(row["city"], row["diet"], tuple(row["allergens"]))
    cart_row = db.execute(
        "select * from public.carts where user_id = %s", (user_id,)
    ).fetchone()
    if not cart_row:
        cart_row = db.execute(
            "insert into public.carts (user_id) values (%s) returning *", (user_id,)
        ).fetchone()
    items = db.execute(
        "select * from public.cart_items where cart_id = %s", (cart_row["id"],)
    ).fetchall()
    cart = Cart(cart_row["restaurant_id"], {r["dish_id"]: r["quantity"] for r in items},
                cart_row["version"])
    return profile, cart_row["id"], cart


def load_menu(db, dish_ids):
    rows = db.execute(
        "select * from public.dishes where id = any(%s)", (list(dish_ids),)
    ).fetchall()
    return {r["id"]: dish_from_row(r) for r in rows}


def load_restaurant(db, restaurant_id):
    row = db.execute(
        "select * from public.restaurants where id = %s", (restaurant_id,)
    ).fetchone()
    if not row:
        raise CommerceError("Restaurant not found")
    return restaurant_from_row(row)


def check_extra_constraints(profile, dish, extra_allergens=(), required_diets=()):
    constrained = replace(profile, allergens=tuple(set(profile.allergens).union(extra_allergens)))
    check_dish(constrained, dish)
    for diet in required_diets:
        check_dish(replace(constrained, diet=diet), dish)


def cart_response(cart, menu):
    return {**view_cart(cart, menu), "version": cart.version, "restaurant_id": cart.restaurant_id}


def add_item(user_id, dish_id: str, quantity: int, *, extra_allergens=(), required_diets=()):
    with connect() as db:
        profile, cart_id, cart = load_cart(db, user_id)
        menu = load_menu(db, [dish_id])
        if dish_id not in menu:
            raise CommerceError("Dish not found")
        dish = menu[dish_id]
        check_extra_constraints(profile, dish, extra_allergens, required_diets)
        restaurant = load_restaurant(db, dish.restaurant_id)
        add_to_cart(cart, profile, restaurant, dish, quantity)
        db.execute(
            """insert into public.cart_items (cart_id, dish_id, quantity) values (%s, %s, %s)
               on conflict (cart_id, dish_id) do update set quantity = excluded.quantity""",
            (cart_id, dish_id, cart.items[dish_id]),
        )
        save_cart(db, cart_id, cart)
        return cart_response(cart, load_menu(db, cart.items))


def replace_cart_item(user_id, dish_id: str, expected_version: int, *, extra_allergens=(), required_diets=()):
    """Replace only the cart version the user explicitly reviewed, atomically."""
    from app.commerce.domain import CommerceError
    with connect() as db:
        profile, cart_id, cart = load_cart(db, user_id)
        if cart.version != expected_version:
            raise CommerceError("Your cart changed. Review it again before switching restaurants.")
        menu = load_menu(db, [dish_id])
        if dish_id not in menu:
            raise CommerceError("Dish not found")
        dish = menu[dish_id]
        check_extra_constraints(profile, dish, extra_allergens, required_diets)
        restaurant = load_restaurant(db, dish.restaurant_id)
        replacement = Cart(version=cart.version)
        add_to_cart(replacement, profile, restaurant, dish, 1)
        db.execute("delete from public.cart_items where cart_id = %s", (cart_id,))
        db.execute("insert into public.cart_items (cart_id, dish_id, quantity) values (%s, %s, %s)",
                   (cart_id, dish_id, 1))
        save_cart(db, cart_id, replacement)
        return cart_response(replacement, menu)


def save_cart(db, cart_id, cart):
    db.execute(
        """update public.carts set restaurant_id = %s, version = %s, updated_at = now()
           where id = %s""", (cart.restaurant_id, cart.version, cart_id),
    )


def get_cart(user_id):
    with connect() as db:
        _, _, cart = load_cart(db, user_id)
        return cart_response(cart, load_menu(db, cart.items))


def set_quantity(user_id, dish_id: str, quantity: int, *, extra_allergens=(), required_diets=()):
    if quantity < 0:
        raise CommerceError("Quantity cannot be negative")
    with connect() as db:
        profile, cart_id, cart = load_cart(db, user_id)
        if dish_id not in cart.items:
            raise CommerceError("Dish is not in cart")
        if quantity == 0:
            del cart.items[dish_id]
            db.execute("delete from public.cart_items where cart_id = %s and dish_id = %s",
                       (cart_id, dish_id))
        else:
            from app.commerce.domain import check_dish
            dish = load_menu(db, [dish_id])[dish_id]
            if not load_restaurant(db, dish.restaurant_id).is_open:
                raise CommerceError("Restaurant is closed")
            check_extra_constraints(profile, dish, extra_allergens, required_diets)
            cart.items[dish_id] = quantity
            db.execute("update public.cart_items set quantity = %s where cart_id = %s and dish_id = %s",
                       (quantity, cart_id, dish_id))
        if not cart.items:
            cart.restaurant_id = None
        cart.version += 1
        save_cart(db, cart_id, cart)
        return cart_response(cart, load_menu(db, cart.items))


def create_preview(user_id, *, extra_allergens=(), required_diets=()):
    with connect() as db:
        profile, cart_id, cart = load_cart(db, user_id)
        menu = load_menu(db, cart.items)
        for dish in menu.values():
            check_extra_constraints(profile, dish, extra_allergens, required_diets)
        preview, summary = preview_order(cart, menu, now())
        restaurant = db.execute(
            "select id, name, cuisine, description from public.restaurants where id = %s",
            (cart.restaurant_id,),
        ).fetchone()
        address = db.execute("select address from public.profiles where user_id = %s",
                             (user_id,)).fetchone()["address"]
        summary["items"] = [{**line, "prep_minutes": menu[line["dish_id"]].prep_minutes}
                            for line in summary["items"]]
        db.execute(
            """insert into public.confirmation_tokens
               (id, user_id, cart_id, cart_version, total_paise, expires_at)
               values (%s, %s, %s, %s, %s, %s)""",
            (preview.confirmation_id, user_id, cart_id, preview.cart_version,
             preview.total_paise, preview.expires_at),
        )
        return {**summary, "restaurant": restaurant, "delivery_address": address,
                "confirmation_id": preview.confirmation_id,
                "expires_at": preview.expires_at}


def submit_order(user_id, confirmation_id: str, *, confirmed=False, high_total_reconfirmed=False,
                 extra_allergens=(), required_diets=()):
    with connect() as db:
        profile, cart_id, cart = load_cart(db, user_id)
        row = db.execute(
            """select * from public.confirmation_tokens
               where id::text = %s and user_id = %s and cart_id = %s for update""",
            (confirmation_id, user_id, cart_id),
        ).fetchone()
        if not row:
            raise CommerceError("A valid preview is required")
        preview = Preview(str(row["id"]), row["cart_version"], row["total_paise"],
                          row["expires_at"], row["consumed_at"] is not None)
        address = db.execute("select address from public.profiles where user_id = %s",
                             (user_id,)).fetchone()["address"]
        if not address:
            raise CommerceError("A delivery address is required")
        if not cart.restaurant_id:
            raise CommerceError("Cart is empty")
        restaurant = load_restaurant(db, cart.restaurant_id)
        menu = load_menu(db, cart.items)
        for dish in menu.values():
            check_extra_constraints(profile, dish, extra_allergens, required_diets)
        order = place_order(cart, profile, restaurant, menu, preview,
                            confirmation_id, now(), confirmed=confirmed,
                            high_total_reconfirmed=high_total_reconfirmed)
        db.execute(
            """insert into public.orders (id, user_id, restaurant_id, total_paise, status,
               delivery_address, created_at) values (%s, %s, %s, %s, %s, %s, %s)""",
            (order["id"], user_id, order["restaurant_id"], order["total_paise"],
             order["status"], address, order["created_at"]),
        )
        for item in order["items"]:
            db.execute(
                """insert into public.order_items
                   (order_id, dish_id, dish_name, unit_price_paise, quantity)
                   values (%s, %s, %s, %s, %s)""",
                (order["id"], item["dish_id"], item["name"],
                 item["unit_price_paise"], item["quantity"]),
            )
        db.execute("insert into public.order_events (order_id, status) values (%s, 'PLACED')",
                   (order["id"],))
        db.execute("update public.confirmation_tokens set consumed_at = now() where id = %s",
                   (confirmation_id,))
        db.execute("delete from public.cart_items where cart_id = %s", (cart_id,))
        save_cart(db, cart_id, cart)
        return order


def track_order(user_id, order_id):
    from app.commerce.domain import ORDER_STAGES

    with connect() as db:
        row = db.execute(
            "select * from public.orders where id = %s and user_id = %s for update",
            (order_id, user_id),
        ).fetchone()
        if not row:
            raise CommerceError("Order not found")
        target = simulated_status(row["created_at"], now(), row["status"] == "CANCELLED")
        if row["status"] != "CANCELLED":
            start, end = ORDER_STAGES.index(row["status"]), ORDER_STAGES.index(target)
            for status in ORDER_STAGES[start + 1:end + 1]:
                db.execute("insert into public.order_events (order_id, status) values (%s, %s)",
                           (order_id, status))
            if end > start:
                db.execute("update public.orders set status = %s, updated_at = now() where id = %s",
                           (target, order_id))
                row["status"] = target
        row["events"] = db.execute(
            "select status, created_at from public.order_events where order_id = %s order by created_at, id",
            (order_id,),
        ).fetchall()
        return row


def list_orders(user_id, *, limit=20, offset=0):
    """List only this user's orders, newest first, with current simulated status."""
    if not 1 <= limit <= 100 or offset < 0:
        raise CommerceError("Invalid order history bounds")
    with connect() as db:
        rows = db.execute(
            """select o.id, o.status, o.total_paise, o.created_at, o.restaurant_id,
                      r.name as restaurant_name
               from public.orders o join public.restaurants r on r.id = o.restaurant_id
               where o.user_id = %s
               order by o.created_at desc, o.id desc limit %s offset %s""",
            (user_id, limit + 1, offset),
        ).fetchall()
    has_more = len(rows) > limit
    rows = rows[:limit]
    current = now()
    for row in rows:
        row["status"] = simulated_status(row["created_at"], current, row["status"] == "CANCELLED")
    return {"orders": rows, "next_offset": offset + limit if has_more else None}


def current_order_summary(user_id):
    """Return active orders with item snapshots, or the latest placed order."""
    current = now()
    with connect() as db:
        columns = """select o.id, o.status, o.total_paise, o.created_at, o.restaurant_id,
                            r.name as restaurant_name
                     from public.orders o join public.restaurants r on r.id = o.restaurant_id
                     where o.user_id = %s"""
        rows = db.execute(
            columns + " and o.created_at > %s and o.status not in ('CANCELLED', 'DELIVERED') "
            "order by o.created_at desc, o.id desc",
            (user_id, current - timedelta(seconds=120)),
        ).fetchall()
        active = bool(rows)
        if not rows:
            rows = db.execute(columns + " order by o.created_at desc, o.id desc limit 1",
                              (user_id,)).fetchall()
        if not rows:
            return {"orders": [], "active": False}
        items = db.execute(
            """select i.order_id, i.dish_id, i.dish_name, i.quantity, i.unit_price_paise
               from public.order_items i join public.orders o on o.id = i.order_id
               where o.user_id = %s and o.id = any(%s)
               order by i.order_id, i.dish_id""",
            (user_id, [row["id"] for row in rows]),
        ).fetchall()
    by_order = {}
    for item in items:
        by_order.setdefault(str(item["order_id"]), []).append(item)
    for row in rows:
        row["status"] = simulated_status(row["created_at"], current, row["status"] == "CANCELLED")
        row["items"] = by_order.get(str(row["id"]), [])
    return {"orders": rows, "active": active}


def recent_order_details(user_id, *, limit=5):
    """Return recent order snapshots belonging to the authenticated user."""
    if not 1 <= limit <= 20:
        raise CommerceError("Invalid order history bounds")
    with connect() as db:
        rows = db.execute(
            """select o.id, o.status, o.total_paise, o.created_at, o.restaurant_id,
                      r.name as restaurant_name
               from public.orders o join public.restaurants r on r.id = o.restaurant_id
               where o.user_id = %s order by o.created_at desc, o.id desc limit %s""",
            (user_id, limit),
        ).fetchall()
        if not rows:
            return {"orders": [], "next_offset": None}
        items = db.execute(
            """select i.order_id, i.dish_id, i.dish_name, i.quantity, i.unit_price_paise
               from public.order_items i join public.orders o on o.id = i.order_id
               where o.user_id = %s and o.id = any(%s) order by i.order_id, i.dish_id""",
            (user_id, [row["id"] for row in rows]),
        ).fetchall()
    by_order = {}
    for item in items:
        by_order.setdefault(str(item["order_id"]), []).append(item)
    current = now()
    for row in rows:
        row["status"] = simulated_status(row["created_at"], current, row["status"] == "CANCELLED")
        row["items"] = by_order.get(str(row["id"]), [])
    return {"orders": rows, "next_offset": None}


def frequent_dishes(user_id, *, limit=5):
    """Rank dishes by distinct non-cancelled orders, then quantity and recency."""
    if not 1 <= limit <= 20:
        raise CommerceError("Invalid frequent dish limit")
    with connect() as db:
        return db.execute(
            """select i.dish_id, i.dish_name, o.restaurant_id, r.name as restaurant_name,
                      count(distinct o.id) as order_count, sum(i.quantity) as quantity,
                      max(o.created_at) as last_ordered_at,
                      (select o2.id::text from public.orders o2
                       join public.order_items i2 on i2.order_id = o2.id
                       where o2.user_id = %s and o2.status <> 'CANCELLED'
                         and i2.dish_id = i.dish_id
                       order by o2.created_at desc, o2.id desc limit 1) as last_order_id
               from public.orders o join public.order_items i on i.order_id = o.id
               join public.restaurants r on r.id = o.restaurant_id
               where o.user_id = %s and o.status <> 'CANCELLED'
               group by i.dish_id, i.dish_name, o.restaurant_id, r.name
               order by order_count desc, quantity desc, last_ordered_at desc, i.dish_id
               limit %s""", (user_id, user_id, limit),
        ).fetchall()


def reorder_selection(user_id, mode):
    """Select an owned, non-cancelled historical order or one usual dish."""
    if mode == "usual":
        dishes = frequent_dishes(user_id, limit=1)
        return [{"dish_id": dishes[0]["dish_id"], "quantity": 1,
                 "source_order_id": dishes[0]["last_order_id"]}] if dishes else []
    if mode != "last":
        raise CommerceError("Unknown reorder option")
    with connect() as db:
        return db.execute(
            """select o.id::text as source_order_id, i.dish_id, sum(i.quantity)::int as quantity
               from public.order_items i join public.orders o on o.id = i.order_id
               where o.user_id = %s and o.id = (
                   select id from public.orders where user_id = %s and status <> 'CANCELLED'
                   order by created_at desc, id desc limit 1
               ) group by i.dish_id order by i.dish_id""", (user_id, user_id),
        ).fetchall()


def _validate_reorder_source(db, user_id, selections):
    source_ids = {selection.get("source_order_id") for selection in selections
                  if selection.get("source_order_id") is not None}
    if len(source_ids) > 1:
        raise CommerceError("Smart Reorder selection contains multiple source orders")
    if not source_ids:
        return None
    source_id = source_ids.pop()
    row = db.execute(
        """select id from public.orders
           where id = %s and user_id = %s and status <> 'CANCELLED'
           for share""", (source_id, user_id),
    ).fetchone()
    if not row:
        raise CommerceError("The order used for Smart Reorder is no longer available.")
    return str(source_id)


def _reorder_plan(db, user_id, selections, extra_allergens=(), required_diets=()):
    """Validate against current catalog, profile and locked cart. No item writes."""
    if not selections or len({s["dish_id"] for s in selections}) != len(selections):
        raise CommerceError("Invalid reorder selection")
    source_order_id = _validate_reorder_source(db, user_id, selections)
    profile, cart_id, cart = load_cart(db, user_id)
    menu = load_menu(db, [*cart.items, *(s["dish_id"] for s in selections)])
    before = cart_response(cart, menu)
    lines = []
    for selection in selections:
        dish_id, quantity = selection["dish_id"], selection["quantity"]
        if dish_id not in menu or not isinstance(quantity, int) or quantity < 1:
            raise CommerceError("A previous dish is no longer available")
        dish = menu[dish_id]
        check_extra_constraints(profile, dish, extra_allergens, required_diets)
        restaurant = load_restaurant(db, dish.restaurant_id)
        add_to_cart(cart, profile, restaurant, dish, quantity)
        lines.append({"dish_id": dish_id, "name": dish.name, "quantity": quantity,
                      "unit_price_paise": dish.price_paise})
    budget = db.execute("select default_budget_paise from public.profiles where user_id = %s",
                        (user_id,)).fetchone()["default_budget_paise"]
    after = cart_response(cart, menu)
    plan = {"items": lines, "restaurant_name": restaurant.name,
            "source_order_id": source_order_id, "cart_before": before,
            "cart_after": after, "budget_paise": budget}
    return plan, cart_id, cart


def prepare_reorder(user_id, selections, *, extra_allergens=(), required_diets=()):
    with connect() as db:
        plan, _, _ = _reorder_plan(db, user_id, selections, extra_allergens, required_diets)
        return plan


def commit_reorder(user_id, expected_plan, *, extra_allergens=(), required_diets=()):
    """Atomically add only the exact, freshly revalidated plan the user reviewed."""
    selections = [{"dish_id": line["dish_id"], "quantity": line["quantity"],
                   "source_order_id": expected_plan.get("source_order_id")}
                  for line in expected_plan["items"]]
    with connect() as db:
        plan, cart_id, cart = _reorder_plan(db, user_id, selections, extra_allergens, required_diets)
        if plan != expected_plan:
            raise CommerceError("Prices or cart changed. Request Smart Reorder again to review.")
        for selection in selections:
            dish_id = selection["dish_id"]
            db.execute(
                """insert into public.cart_items (cart_id, dish_id, quantity) values (%s, %s, %s)
                   on conflict (cart_id, dish_id) do update set quantity = excluded.quantity""",
                (cart_id, dish_id, cart.items[dish_id]),
            )
        save_cart(db, cart_id, cart)
        return plan["cart_after"]


def cancel_order(user_id, order_id):
    with connect() as db:
        row = db.execute(
            "select * from public.orders where id = %s and user_id = %s for update",
            (order_id, user_id),
        ).fetchone()
        if not row:
            raise CommerceError("Order not found")
        status = simulated_status(row["created_at"], now(), row["status"] == "CANCELLED")
        if row["status"] == "CANCELLED" or not can_cancel(status):
            raise CommerceError("Order cannot be cancelled")
        db.execute("update public.orders set status = 'CANCELLED', updated_at = now() where id = %s",
                   (order_id,))
        db.execute("insert into public.order_events (order_id, status) values (%s, 'CANCELLED')",
                   (order_id,))
        return {"order_id": order_id, "status": "CANCELLED"}
