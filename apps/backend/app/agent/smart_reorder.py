"""Explicit, two-step reorder requests. Reordering only adds to the cart."""

import re


def reorder_request(text: str) -> str | None:
    phrase = " ".join(text.casefold().strip().rstrip(".!?।").split())
    if re.fullmatch(r"(?:(?:can|could|would) you (?:please )?|please )?"
                    r"(?:reorder|order|add) (?:my |the )?(?:usual|favorite|favourite)"
                    r"(?: (?:food|dish|meal|order))?(?: again| to (?:my|the) cart)?", phrase):
        return "usual"
    if re.fullmatch(r"(?:please )?(?:reorder|order again|repeat) (?:my |the )?"
                    r"(?:last|previous|previous completed|most recent) order", phrase):
        return "last"
    if re.fullmatch(r"(?:mera|mere) (?:usual|favorite|favourite) (?:food|dish|order) "
                    r"(?:dobara|phir se) (?:add|order) kar do", phrase):
        return "usual"
    if re.fullmatch(r"(?:mera|mere) (?:pichla|pichhle|last) order (?:dobara|phir se) "
                    r"(?:add|order) kar do", phrase):
        return "last"
    return None


def reorder_reply(plan, hinglish=False):
    lines = ["Smart Reorder · " + plan["restaurant_name"]]
    for item in plan["items"]:
        lines.append(f"{item['quantity']} × {item['name']} · ₹{item['unit_price_paise'] / 100:.2f} each")
    total = plan["cart_after"]["total_paise"]
    lines.append(f"{'Cart total add karne ke baad' if hinglish else 'Cart total after adding'} ₹{total / 100:.2f}")
    if total > plan["budget_paise"]:
        lines.append(f"{'Default budget se zyada hai' if hinglish else 'Above your default budget'} "
                     f"(₹{plan['budget_paise'] / 100:.2f}).")
    lines.append("Cart mein add karun? Haan boliye." if hinglish else "Add these items to your cart? Reply yes to confirm.")
    return "\n".join(lines)
