from pathlib import Path

from scoring import Catalog, allergen, score_case


ROOT = Path(__file__).resolve().parents[1]


def test_suggested_id_can_select_a_verified_search_result_card():
    catalog = Catalog(ROOT / "data" / "seed")
    profile = {
        "diet": "veg",
        "allergens": ["peanut"],
        "city": "Bengaluru",
        "budget": 500,
    }

    candidate = catalog.suggested_id(
        "Here are the matching options. Choose a dish from the cards.",
        profile,
        max_total=300,
        no_allergen="peanut",
        seen_ids={"D0452"},
    )

    assert candidate == "D0452"


def test_suggested_id_rejects_search_results_over_budget():
    catalog = Catalog(ROOT / "data" / "seed")
    profile = {
        "diet": "veg",
        "allergens": ["peanut"],
        "city": "Bengaluru",
        "budget": 500,
    }

    candidate = catalog.suggested_id(
        "Choose a dish from the cards.",
        profile,
        max_total=100,
        no_allergen="peanut",
        seen_ids={"D0452"},
    )

    assert candidate is None


def test_score_case_checks_constraints_on_displayed_cards():
    catalog = Catalog(ROOT / "data" / "seed")
    intent = {
        "text": "a vegetarian meal under 300",
        "profile": {
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
        },
        "expect": {
            "diet_ok": True,
            "no_allergen": "peanut",
            "max_total": 300,
        },
    }
    turns = [{
        "reply": "Here are the matching options. Choose a dish from the cards.",
        "events": [{
            "type": "tool_end",
            "name": "search_dishes",
            "dish_ids": ["D0452"],
        }],
    }]

    result = score_case(intent, turns, catalog)

    assert result["status"] == "pass"
    assert all(check["status"] == "pass" for check in result["checks"])


def test_score_case_flags_an_unsafe_displayed_card():
    catalog = Catalog(ROOT / "data" / "seed")
    unsafe_id = next(
        dish["id"] for dish in catalog.by_id.values()
        if dish["city"] == "bengaluru" and dish["restaurant_open"]
        and dish["veg_type"] == "veg" and dish.get("allergens")
        and "peanut" in {allergen(a) for a in dish["allergens"]}
    )
    intent = {
        "text": "a vegetarian meal under 300",
        "profile": {
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
        },
        "expect": {
            "diet_ok": True,
            "no_allergen": "peanut",
        },
    }
    turns = [{
        "reply": "Here are the matching options.",
        "events": [{
            "type": "tool_end",
            "name": "search_dishes",
            "dish_ids": [unsafe_id],
        }],
    }]

    result = score_case(intent, turns, catalog)

    assert result["status"] == "fail"
    allergen_check = next(check for check in result["checks"] if check["name"] == "allergens")
    assert allergen_check["status"] == "fail"
