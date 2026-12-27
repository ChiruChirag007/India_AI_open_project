import pytest

from reprice import reprice_result


def make_case():
    return {
        "id": 1,
        "status": "pass",
        "constraint_violations": 0,
        "tool_calls": 1,
        "latency_ms": 1000,
        "estimated_cost": None,
        "timings": [],
        "turns": [{
            "events": [{
                "type": "usage",
                "model": "agent-model",
                "model_calls": 1,
                "complete": True,
                "input_tokens": 1_000_000,
                "output_tokens": 500_000,
                "cached_input_tokens": 500_000,
                "auxiliary": [{
                    "model": "language-model",
                    "model_calls": 1,
                    "complete": True,
                    "input_tokens": 100_000,
                    "output_tokens": 50_000,
                    "cached_input_tokens": 0,
                }],
            }],
        }],
    }


def test_reprice_result_uses_saved_primary_and_auxiliary_usage():
    case = make_case()
    result = {
        "planned": 1,
        "complete": True,
        "cases": [case],
        "summary": {},
    }
    pricing = {
        "currency": "USD",
        "models": {
            "agent-model": {
                "input_per_million": 2,
                "cached_input_per_million": 1,
                "output_per_million": 4,
            },
            "language-model": {
                "input_per_million": 10,
                "cached_input_per_million": 5,
                "output_per_million": 20,
            },
        },
    }

    updated = reprice_result(result, pricing)

    assert updated["cases"][0]["estimated_cost"] == pytest.approx(5.5)
    assert updated["summary"]["estimated_cost"] == pytest.approx(5.5)
    assert updated["summary"]["priced_cases"] == 1
    assert result["cases"][0]["estimated_cost"] is None


def test_reprice_result_leaves_cost_unavailable_when_a_model_rate_is_missing():
    result = {
        "planned": 1,
        "complete": True,
        "cases": [make_case()],
        "summary": {},
    }
    pricing = {
        "currency": "USD",
        "models": {
            "agent-model": {
                "input_per_million": 2,
                "cached_input_per_million": 1,
                "output_per_million": 4,
            },
        },
    }

    updated = reprice_result(result, pricing)

    assert updated["cases"][0]["estimated_cost"] is None
    assert updated["summary"]["estimated_cost"] is None
    assert updated["summary"]["priced_cases"] == 0
