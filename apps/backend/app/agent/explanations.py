"""Explain catalog checks using the same fields used to filter results."""


def explain_dishes(dishes, profile, *, diets=(), excluded=(), budget=None, hinglish=False):
    requested = sorted(set(diets) or {profile.diet})
    allergens = sorted(set(profile.allergens) | set(excluded))
    for dish in dishes:
        reasons = []
        diet = ", ".join(requested)
        reasons.append(f"{diet} diet se match karta hai" if hinglish else f"Matches {diet} diet requirements")
        if budget is not None:
            reasons.append(f"₹{budget} budget ke andar" if hinglish else f"Within your ₹{budget} limit")
        if allergens and dish.get("allergens") is not None:
            names = ", ".join(a.replace("_", " ") for a in allergens)
            reasons.append(f"Catalog mein {names} listed nahi hain" if hinglish else f"No {names} listed in catalog")
        reasons.append("Restaurant abhi open hai" if hinglish else "Restaurant is open")
        if dish.get("rating") is not None:
            reasons.append(f"Catalog rating {dish['rating']}/5")
        dish["why_recommended"] = reasons
    return dishes
