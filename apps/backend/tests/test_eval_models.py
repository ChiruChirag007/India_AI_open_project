import pytest
from pydantic import ValidationError

from app.models.schemas import EvalTokenRequest, Diet


@pytest.mark.parametrize(
    "diet",
    ["veg", "jain", "eggetarian", "nonveg"],
)
def test_supported_diets(diet: str) -> None:
    request = EvalTokenRequest(
        diet=diet,
        allergens=["peanut"],
        city="Mumbai",
        budget=500,
    )

    assert request.diet == Diet(diet)
    assert request.budget == 500


def test_empty_allergens() -> None:
    request = EvalTokenRequest(
        diet="veg",
        allergens=[],
        city="Pune",
        budget=300,
    )

    assert request.allergens == []


def test_invalid_diet() -> None:
    with pytest.raises(ValidationError):
        EvalTokenRequest(
            diet="unknown",
            allergens=[],
            city="Delhi",
            budget=500,
        )


@pytest.mark.parametrize("budget", [0, -1, -500])
def test_invalid_budget(budget: int) -> None:
    with pytest.raises(ValidationError):
        EvalTokenRequest(
            diet="veg",
            allergens=[],
            city="Mumbai",
            budget=budget,
        )


def test_missing_city() -> None:
    with pytest.raises(ValidationError):
        EvalTokenRequest(
            diet="veg",
            allergens=[],
            budget=500,
        )