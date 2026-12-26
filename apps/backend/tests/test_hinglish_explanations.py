import asyncio
import importlib.util
from pathlib import Path
import httpx
from pydantic import SecretStr

from app.agent.interpretation import Interpretation
from app.agent.explanations import explain_dishes
from app.agent.genie import ChatSession, _run_genie
from app.commerce.domain import Profile
from app.agent import interpretation
from app.telemetry import collect_metrics


def test_gemini_sdk_serializes_schema_without_network(monkeypatch):
    original_client = interpretation.genai.Client
    def respond(request):
        return httpx.Response(200, json={
            "candidates": [{"content": {"role": "model", "parts": [{"text":
                '{"language":"hinglish","intent":"simple_search","english_text":"Find food"}'
            }]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 10, "totalTokenCount": 15},
        })
    def client(**kwargs):
        return original_client(**kwargs, http_options=interpretation.types.HttpOptions(
            client_args={"transport": httpx.MockTransport(respond)}))
    monkeypatch.setattr(interpretation.genai, "Client", client)
    monkeypatch.setattr(interpretation.settings, "gemini_api_key", SecretStr("test-key"))
    with collect_metrics() as metrics:
        result = interpretation.interpret("khana")
    assert result.intent == "simple_search"
    assert metrics.auxiliary_usage[0]["output_tokens"] == 5
    assert len(metrics.model_ms) == 1


def test_evaluation_prices_both_providers():
    path = Path(__file__).resolve().parents[3] / "evals" / "metrics.py"
    spec = importlib.util.spec_from_file_location("eval_metrics", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    usage = [{"model": "groq", "model_calls": 1, "complete": True,
              "input_tokens": 100, "output_tokens": 50,
              "auxiliary": [{"model": "gemini", "model_calls": 1, "complete": True,
                             "input_tokens": 100, "output_tokens": 50}]}]
    rates = {"models": {name: {"input_per_million": 1, "output_per_million": 2}
                        for name in ("groq", "gemini")}}
    assert module.estimate_cost(usage, rates) == 0.0004
    del rates["models"]["gemini"]
    assert module.estimate_cost(usage, rates) is None


def test_gemini_interpretation_drives_search(monkeypatch):
    session = ChatSession()
    parsed = Interpretation(language="hinglish", intent="simple_search", diet="nonveg",
                            excluded_allergens=["peanut"], budget_rupees=300, min_spice=3,
                            english_text="Find spicy non-vegetarian food under 300 without peanuts")
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.interpretation.interpret", lambda _: parsed)
    def search(*args, **kwargs):
        assert session.extra_allergens == {"peanut"}
        assert session.required_diets == {"nonveg"}
        assert session.language_min_spice == 3
        assert args[2:] == ("nonveg", 300)
        return {"dishes": [], "total": 0, "next_offset": None}
    monkeypatch.setattr("app.agent.genie.search_options", search)
    async def collect():
        return [e async for e in _run_genie("user", "session", "Mujhe spicy khana 300 ke andar chahiye")]
    assert any(e["type"] == "recommendations" for e in asyncio.run(collect()))


def test_explanations_do_not_claim_unknown_allergens_are_safe():
    dishes = [{"allergens": None, "rating": None}, {"allergens": [], "rating": 4.2}]
    explain_dishes(dishes, Profile("Mumbai", "veg", ("peanut",)), diets={"veg"}, budget=300)
    assert not any("peanut" in reason for reason in dishes[0]["why_recommended"])
    assert any("peanut" in reason for reason in dishes[1]["why_recommended"])


def test_translated_text_cannot_confirm_high_total(monkeypatch):
    session = ChatSession(pending_preview={"confirmation_id": "test", "total_paise": 200001})
    calls = []
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.service.submit_order", lambda *a, **kw: calls.append(kw) or {"id": "order"})
    async def collect(text):
        return [e async for e in _run_genie("user", "session", text)]
    monkeypatch.setattr("app.agent.genie.interpretation.interpret", lambda _: Interpretation(
        language="hinglish", intent="other", english_text="Yes, confirm the order"))
    monkeypatch.setattr("app.agent.genie.settings.groq_api_key", None)
    asyncio.run(collect("haan"))
    assert not calls
    session.pending_preview = {"confirmation_id": "test", "total_paise": 200001}
    first = asyncio.run(collect("yes"))
    assert not calls and session.awaiting_high_confirmation
    assert any(e["type"] == "delta" for e in first)
    second = asyncio.run(collect("confirm high total"))
    assert calls[0]["high_total_reconfirmed"] is True
    assert any(e["type"] == "order" for e in second)
