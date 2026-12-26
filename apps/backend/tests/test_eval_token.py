from types import SimpleNamespace

from pydantic import SecretStr

from app.api import eval as eval_api
from app.models.schemas import EvalTokenRequest


def test_eval_token_creates_profile_and_returns_access_token(monkeypatch) -> None:
    user_id = "00000000-0000-0000-0000-000000000123"
    inserted_profiles = []
    created_users = []

    class FakeTable:
        def insert(self, row):
            inserted_profiles.append(row)
            return self

        def execute(self):
            return None

    admin = SimpleNamespace(
        auth=SimpleNamespace(
            admin=SimpleNamespace(
                create_user=lambda attributes: (
                    created_users.append(attributes)
                    or SimpleNamespace(user=SimpleNamespace(id=user_id))
                ),
                delete_user=lambda deleted_user_id: None,
            )
        ),
        table=lambda table_name: FakeTable(),
    )
    public = SimpleNamespace(
        auth=SimpleNamespace(
            sign_in_with_password=lambda credentials: SimpleNamespace(
                session=SimpleNamespace(access_token="test-access-token")
            )
        )
    )
    clients = []

    def fake_create_client(url, key):
        clients.append((url, key))
        return admin if key == "service-role" else public

    monkeypatch.setattr(
        eval_api,
        "settings",
        SimpleNamespace(
            enable_eval_tokens=True,
            supabase_url="https://example.supabase.co",
            supabase_anon_key=SecretStr("anon"),
            supabase_service_role_key=SecretStr("service-role"),
        ),
    )
    monkeypatch.setattr(eval_api, "create_client", fake_create_client)

    response = eval_api.create_eval_token(
        EvalTokenRequest(
            diet="veg",
            allergens=[" Peanuts ", "gluten"],
            city="Mumbai",
            budget=500,
        )
    )

    assert response.token == "test-access-token"
    assert len(clients) == 2
    assert created_users[0]["email_confirm"] is True
    assert inserted_profiles == [
        {
            "user_id": user_id,
            "city": "Mumbai",
            "address": "Evaluation test address, Mumbai",
            "diet": "veg",
            "allergens": ["peanuts", "gluten"],
            "default_budget_paise": 50000,
        }
    ]
