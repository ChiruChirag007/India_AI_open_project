from app.agent.genie import allergen_blocked_search_reply


def test_explains_when_matching_dishes_conflict_with_saved_allergens():
    reply = allergen_blocked_search_reply({
        "dishes": [],
        "blocked_reasons": {"Dish contains an excluded allergen": 23},
    })

    assert reply is not None
    assert "saved allergen restrictions" in reply
    assert "won't add" in reply


def test_does_not_claim_an_allergen_conflict_when_results_are_available():
    reply = allergen_blocked_search_reply({
        "dishes": [{"id": "D0001"}],
        "blocked_reasons": {"Dish contains an excluded allergen": 1},
    })

    assert reply is None
