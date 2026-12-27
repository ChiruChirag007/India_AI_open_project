"""Shared group carts with authenticated membership and host-only checkout."""

from datetime import timedelta
from hashlib import sha256
import secrets
from uuid import UUID, uuid4

from app.commerce.domain import Cart, CommerceError, Preview, Profile, place_order, preview_order
from app.commerce.service import (
    check_extra_constraints, connect, load_menu, load_restaurant, now,
)

GROUP_LIFETIME = timedelta(hours=2)


def _uuid(value) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise CommerceError("Group order not found") from exc


def _group(db, group_id, *, for_update=False):
    suffix = " for update" if for_update else ""
    row = db.execute(
        "select * from public.group_orders where id = %s" + suffix,
        (_uuid(group_id),),
    ).fetchone()
    if not row:
        raise CommerceError("Group order not found")
    return row


def _profile(db, user_id):
    row = db.execute(
        "select display_name, city, address, diet, allergens from public.profiles where user_id = %s",
        (user_id,),
    ).fetchone()
    if not row:
        raise CommerceError("Create your user profile before joining a group order")
    return row


def _require_member(db, group_id, user_id):
    member = db.execute(
        "select 1 from public.group_order_members where group_order_id = %s and user_id = %s",
        (_uuid(group_id), user_id),
    ).fetchone()
    if not member:
        raise CommerceError("You are not a member of this group order")


def _ensure_open(group):
    if group["status"] != "OPEN" or group["expires_at"] <= now():
        raise CommerceError("This group order is closed or expired")


def _items(db, group_id):
    return db.execute(
        """select gi.group_order_id, gi.user_id, gi.dish_id, gi.quantity,
                  p.display_name as contributor_name, p.diet, p.allergens,
                  d.name, d.price_paise, d.restaurant_id
           from public.group_order_items gi
           join public.profiles p on p.user_id = gi.user_id
           join public.dishes d on d.id = gi.dish_id
           where gi.group_order_id = %s
           order by gi.created_at, p.display_name, d.name""",
        (_uuid(group_id),),
    ).fetchall()


def _group_cart(db, group):
    rows = db.execute(
        """select dish_id, sum(quantity)::integer as quantity
           from public.group_order_items where group_order_id = %s
           group by dish_id order by dish_id""",
        (group["id"],),
    ).fetchall()
    quantities = {row["dish_id"]: row["quantity"] for row in rows}
    if quantities and not group["restaurant_id"]:
        raise CommerceError("Group order restaurant is missing")
    return Cart(group["restaurant_id"], quantities, group["version"]), load_menu(db, quantities)


def _validate_contributions(db, group, menu, host_profile):
    rows = _items(db, group["id"])
    if not rows:
        raise CommerceError("Group cart is empty")
    restaurant = load_restaurant(db, group["restaurant_id"])
    if not restaurant.is_open or restaurant.city.casefold() != host_profile.city.casefold():
        raise CommerceError("Group restaurant is closed or outside the host's city")
    for row in rows:
        dish = menu.get(row["dish_id"])
        if not dish or dish.restaurant_id != restaurant.id:
            raise CommerceError("Group cart contains a dish from a different restaurant")
        contributor_profile = Profile(
            host_profile.city, row["diet"], tuple(row["allergens"] or ()),
        )
        check_extra_constraints(contributor_profile, dish)
    return restaurant, rows


def _view(db, group, current_user_id):
    host = db.execute(
        "select display_name from public.profiles where user_id = %s",
        (group["host_user_id"],),
    ).fetchone()
    restaurant = None
    if group["restaurant_id"]:
        restaurant = db.execute(
            "select id, name from public.restaurants where id = %s",
            (group["restaurant_id"],),
        ).fetchone()
    members = db.execute(
        """select m.user_id, p.display_name from public.group_order_members m
           join public.profiles p on p.user_id = m.user_id
           where m.group_order_id = %s order by m.joined_at""",
        (group["id"],),
    ).fetchall()
    item_rows = _items(db, group["id"])
    items = []
    total_paise = 0
    for row in item_rows:
        subtotal = row["price_paise"] * row["quantity"]
        total_paise += subtotal
        items.append({
            "dish_id": row["dish_id"], "name": row["name"], "quantity": row["quantity"],
            "unit_price_paise": row["price_paise"], "subtotal_paise": subtotal,
            "contributor": row["contributor_name"],
            "can_edit": str(row["user_id"]) == str(current_user_id),
        })
    status = group["status"]
    if status == "OPEN" and group["expires_at"] <= now():
        status = "EXPIRED"
    return {
        "id": str(group["id"]), "host": host["display_name"] if host else "Host",
        "is_host": str(group["host_user_id"]) == str(current_user_id),
        "restaurant": restaurant, "status": status, "version": group["version"],
        "expires_at": group["expires_at"], "members": [
            {"display_name": member["display_name"],
             "is_host": str(member["user_id"]) == str(group["host_user_id"])}
            for member in members
        ],
        "items": items, "total_paise": total_paise,
        "placed_order_id": str(group["placed_order_id"]) if group["placed_order_id"] else None,
    }


def create_group_order(host_user_id):
    invite_token = secrets.token_urlsafe(32)
    expires_at = now() + GROUP_LIFETIME
    group_id = uuid4()
    with connect() as db:
        _profile(db, host_user_id)
        group = db.execute(
            """insert into public.group_orders (id, host_user_id, invite_hash, expires_at)
               values (%s, %s, %s, %s) returning *""",
            (group_id, host_user_id, sha256(invite_token.encode()).hexdigest(), expires_at),
        ).fetchone()
        db.execute(
            "insert into public.group_order_members (group_order_id, user_id) values (%s, %s)",
            (group_id, host_user_id),
        )
        return {**_view(db, group, host_user_id), "invite_token": invite_token}


def join_group_order(user_id, invite_token):
    token = invite_token.strip()
    if not token or len(token) > 128:
        raise CommerceError("Invalid group invite")
    with connect() as db:
        _profile(db, user_id)
        group = db.execute(
            "select * from public.group_orders where invite_hash = %s for update",
            (sha256(token.encode()).hexdigest(),),
        ).fetchone()
        if not group:
            raise CommerceError("Group invite not found")
        _ensure_open(group)
        db.execute(
            """insert into public.group_order_members (group_order_id, user_id)
               values (%s, %s) on conflict (group_order_id, user_id) do nothing""",
            (group["id"], user_id),
        )
        return _view(db, group, user_id)


def get_group_order(user_id, group_id):
    with connect() as db:
        group = _group(db, group_id)
        _require_member(db, group["id"], user_id)
        return _view(db, group, user_id)


def add_group_item(user_id, group_id, dish_id, quantity):
    if not 1 <= quantity <= 99:
        raise CommerceError("Group item quantity must be between 1 and 99")
    with connect() as db:
        group = _group(db, group_id, for_update=True)
        _ensure_open(group)
        _require_member(db, group["id"], user_id)
        host_profile = _profile(db, group["host_user_id"])
        member_row = _profile(db, user_id)
        menu = load_menu(db, [dish_id])
        dish = menu.get(dish_id)
        if not dish:
            raise CommerceError("Dish not found")
        restaurant = load_restaurant(db, dish.restaurant_id)
        profile = Profile(host_profile["city"], member_row["diet"], tuple(member_row["allergens"] or ()))
        check_extra_constraints(profile, dish)
        if not restaurant.is_open or restaurant.city.casefold() != host_profile["city"].casefold():
            raise CommerceError("Restaurant is closed or outside the host's city")
        if group["restaurant_id"] not in (None, restaurant.id):
            raise CommerceError("A group order can contain dishes from one restaurant only")
        group_cart, existing_menu = _group_cart(db, group)
        if group_cart.items:
            for existing in existing_menu.values():
                if not load_restaurant(db, existing.restaurant_id).is_open:
                    raise CommerceError("Restaurant is closed")
        from app.commerce.domain import add_to_cart
        add_to_cart(group_cart, profile, restaurant, dish, quantity)
        db.execute(
            """insert into public.group_order_items (group_order_id, user_id, dish_id, quantity)
               values (%s, %s, %s, %s)
               on conflict (group_order_id, user_id, dish_id)
               do update set quantity = public.group_order_items.quantity + excluded.quantity""",
            (group["id"], user_id, dish_id, quantity),
        )
        group = db.execute(
            """update public.group_orders set restaurant_id = %s, version = %s
               where id = %s returning *""",
            (group_cart.restaurant_id, group_cart.version, group["id"]),
        ).fetchone()
        return _view(db, group, user_id)


def set_group_item_quantity(user_id, group_id, dish_id, quantity):
    if not 0 <= quantity <= 99:
        raise CommerceError("Group item quantity must be between 0 and 99")
    with connect() as db:
        group = _group(db, group_id, for_update=True)
        _ensure_open(group)
        _require_member(db, group["id"], user_id)
        row = db.execute(
            """select user_id, quantity from public.group_order_items
               where group_order_id = %s and dish_id = %s and user_id = %s
               for update""",
            (_uuid(group_id), dish_id, user_id),
        ).fetchone()
        if not row:
            raise CommerceError("Dish is not in this group order")
        owner_id = row["user_id"]
        if quantity == 0:
            db.execute(
                "delete from public.group_order_items where group_order_id = %s and user_id = %s and dish_id = %s",
                (_uuid(group_id), owner_id, dish_id),
            )
        else:
            owner_profile = _profile(db, owner_id)
            host_profile = _profile(db, group["host_user_id"])
            dish = load_menu(db, [dish_id]).get(dish_id)
            if not dish:
                raise CommerceError("Dish not found")
            restaurant = load_restaurant(db, dish.restaurant_id)
            if group["restaurant_id"] != restaurant.id:
                raise CommerceError("A group order can contain dishes from one restaurant only")
            profile = Profile(host_profile["city"], owner_profile["diet"], tuple(owner_profile["allergens"] or ()))
            check_extra_constraints(profile, dish)
            if not restaurant.is_open or restaurant.city.casefold() != host_profile["city"].casefold():
                raise CommerceError("Restaurant is closed or outside the host's city")
            db.execute(
                """update public.group_order_items set quantity = %s
                   where group_order_id = %s and user_id = %s and dish_id = %s""",
                (quantity, _uuid(group_id), owner_id, dish_id),
            )
        remaining = db.execute(
            "select 1 from public.group_order_items where group_order_id = %s limit 1",
            (_uuid(group_id),),
        ).fetchone()
        db.execute(
            """update public.group_orders set version = version + 1, restaurant_id = %s
               where id = %s""",
            (group["restaurant_id"] if remaining else None, _uuid(group_id)),
        )
        group = _group(db, group_id)
        return _view(db, group, user_id)


def create_group_preview(user_id, group_id):
    with connect() as db:
        group = _group(db, group_id, for_update=True)
        _ensure_open(group)
        if str(group["host_user_id"]) != str(user_id):
            raise CommerceError("Only the group host can preview the order")
        host_profile_row = _profile(db, user_id)
        if not host_profile_row["address"]:
            raise CommerceError("A delivery address is required")
        host_profile = Profile(host_profile_row["city"], host_profile_row["diet"],
                               tuple(host_profile_row["allergens"] or ()))
        cart, menu = _group_cart(db, group)
        restaurant, _ = _validate_contributions(db, group, menu, host_profile)
        preview, summary = preview_order(cart, menu, now())
        summary["items"] = [{**item, "prep_minutes": menu[item["dish_id"]].prep_minutes}
                            for item in summary["items"]]
        restaurant_info = {"id": restaurant.id, "name": restaurant.name, "cuisine": restaurant.cuisine}
        db.execute(
            """insert into public.group_confirmation_tokens
               (id, group_order_id, group_version, total_paise, expires_at)
               values (%s, %s, %s, %s, %s)""",
            (preview.confirmation_id, group["id"], preview.cart_version,
             preview.total_paise, preview.expires_at),
        )
        return {**summary, "restaurant": restaurant_info,
                "delivery_address": host_profile_row["address"],
                "version": cart.version,
                "confirmation_id": preview.confirmation_id, "expires_at": preview.expires_at}


def place_group_order(user_id, group_id, confirmation_id, *, confirmed=False,
                      high_total_reconfirmed=False):
    with connect() as db:
        group = _group(db, group_id, for_update=True)
        _ensure_open(group)
        if str(group["host_user_id"]) != str(user_id):
            raise CommerceError("Only the group host can place the order")
        row = db.execute(
            """select * from public.group_confirmation_tokens
               where id = %s and group_order_id = %s for update""",
            (_uuid(confirmation_id), group["id"]),
        ).fetchone()
        if not row:
            raise CommerceError("A valid group preview is required")
        host_profile_row = _profile(db, user_id)
        host_profile = Profile(host_profile_row["city"], host_profile_row["diet"],
                               tuple(host_profile_row["allergens"] or ()))
        if not host_profile_row["address"]:
            raise CommerceError("A delivery address is required")
        cart, menu = _group_cart(db, group)
        restaurant, _ = _validate_contributions(db, group, menu, host_profile)
        preview = Preview(str(row["id"]), row["group_version"], row["total_paise"],
                          row["expires_at"], row["consumed_at"] is not None)
        order_profile = Profile(host_profile.city, "nonveg", ())
        order = place_order(cart, order_profile, restaurant, menu, preview,
                            confirmation_id, now(), confirmed=confirmed,
                            high_total_reconfirmed=high_total_reconfirmed)
        db.execute(
            """insert into public.orders (id, user_id, restaurant_id, total_paise, status,
               delivery_address, created_at) values (%s, %s, %s, %s, %s, %s, %s)""",
            (order["id"], user_id, order["restaurant_id"], order["total_paise"],
             order["status"], host_profile_row["address"], order["created_at"]),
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
        db.execute("update public.group_confirmation_tokens set consumed_at = now() where id = %s",
                   (_uuid(confirmation_id),))
        db.execute(
            """update public.group_orders set status = 'PLACED', placed_order_id = %s
               where id = %s""",
            (order["id"], group["id"]),
        )
        return order
