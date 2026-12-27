"""Recognize read-only order questions without treating them as checkout actions."""

import re
from datetime import timedelta, timezone


def frequent_dish_add_index(text: str) -> int | None:
    """Return the zero-based list index for an explicit ordinal add request."""
    ordinal = (
        r"\d+(?:st|nd|rd|th)?|first|second|third|fourth|fifth|"
        r"pehla|pahla|pehli|pehle|dusra|doosra|dusri|doosri|dusre|"
        r"teesra|tisra|teesri|teesre"
    )
    suffix = r"(?:\s+(?:wala|wali|wale|one|item|dish))?(?:\s+ko)?"
    add_action = (
        r"(?:add\s+to\s+(?:my\s+)?cart(?:\s+(?:kar\s+do|kardo|karo))?|"
        r"cart\s+mein\s+add\s+(?:kar\s+do|kardo|karo)|"
        r"add\s+(?:kar\s+do|kardo|karo)\s+to\s+(?:my\s+)?cart)"
    )
    phrase = " ".join(text.casefold().strip().rstrip(".!?।").split())
    patterns = (
        rf"(?:please\s+)?(?P<ordinal>{ordinal}){suffix}\s+{add_action}",
        rf"(?:please\s+)?add\s+(?:the\s+)?(?P<ordinal>{ordinal}){suffix}\s+to\s+(?:my|the)\s+cart",
    )
    words = {
        "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
        "pehla": 1, "pahla": 1, "pehli": 1, "pehle": 1,
        "dusra": 2, "doosra": 2, "dusri": 2, "doosri": 2, "dusre": 2,
        "teesra": 3, "tisra": 3, "teesri": 3, "teesre": 3,
    }
    for pattern in patterns:
        match = re.fullmatch(pattern, phrase)
        if match:
            value = match.group("ordinal")
            number = re.match(r"\d+", value)
            return (int(number.group()) if number else words[value]) - 1
    return None


def order_insight_request(text: str) -> str | None:
    phrase = " ".join(text.casefold().strip().rstrip(".!?।").split())
    prefix = r"(?:(?:can|could|would) you (?:please )?|please )?"
    if re.fullmatch(prefix + r"(?:tell me (?:about )?|show me |what (?:is|are) )?"
                    r"my (?:frequent orders?|usual orders?|most (?:frequent|ordered) (?:orders?|dishes?))", phrase):
        return "frequent_orders"
    if re.fullmatch(r"(?:what do i order (?:the )?most|what (?:are|is) my usual (?:orders?|food)|"
                    r"(?:mere|mera) (?:usual|frequent) orders? (?:batao|bata do))", phrase):
        return "frequent_orders"
    if re.fullmatch(prefix + r"(?:tell me (?:about )?|show me |what (?:is|was) )?"
                    r"my (?:previous|past|last|recent) orders?(?: details| history)?", phrase):
        return "order_history"
    if re.fullmatch(prefix + r"(?:show me |tell me (?:about )?)?(?:my )?order history", phrase):
        return "order_history"
    if re.fullmatch(r"what did i order (?:last time|before|previously)", phrase):
        return "order_history"
    return None


def format_date(value):
    if hasattr(value, "astimezone"):
        return value.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%d %b %Y, %I:%M %p IST")
    return str(value)


def history_reply(orders, hinglish=False):
    if not orders:
        return "Abhi koi placed order nahi hai." if hinglish else "You have no placed orders yet."
    lines = ["Aapke recent orders" if hinglish else "Your recent orders"]
    for order in orders:
        status = order["status"].replace("_", " ").title()
        lines.append(f"\n{order['restaurant_name']} · {status} · {format_date(order['created_at'])}")
        for item in order.get("items", []):
            lines.append(f"- {item['quantity']} × {item['dish_name']}")
        lines.append(f"₹{order['total_paise'] / 100:.2f} · ID {order['id']}")
    return "\n".join(lines)


def frequent_reply(dishes, hinglish=False):
    if not dishes:
        return ("Abhi frequent orders batane ke liye koi placed order nahi hai."
                if hinglish else "You have no non-cancelled orders to identify frequent dishes yet.")
    lines = ["Aapki sabse zyada ordered dishes" if hinglish else "Your most frequently ordered dishes"]
    for dish in dishes:
        count = dish["order_count"]
        lines.append(f"- {dish['dish_name']} · {dish['restaurant_name']} · "
                     f"{count} {'order' if count == 1 else 'orders'}")
    return "\n".join(lines)
