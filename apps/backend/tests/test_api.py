from fastapi.testclient import TestClient

from app.main import app
from app.models.schemas import Diet, EvalTokenRequest

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_eval_token_request_accepts_contract_fields() -> None:
    request = EvalTokenRequest(
        diet="veg",
        allergens=["peanuts"],
        city="Mumbai",
        budget=500,
    )

    assert request.diet is Diet.VEG
    assert request.budget == 500
