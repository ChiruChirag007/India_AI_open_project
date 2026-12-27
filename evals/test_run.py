import pytest

from run import compact_event, merge_case_results


def test_compact_search_event_keeps_ids_from_broad_search_result():
    event = compact_event({
        "type": "tool_end",
        "name": "search_dishes",
        "status": "success",
        "result": {
            "dishes": [{"id": "D0001"}, {"id": "D0002"}],
            "eta_unverified": True,
        },
    })

    assert event == {
        "type": "tool_end",
        "name": "search_dishes",
        "status": "success",
        "eta_unverified": True,
        "dish_ids": ["D0001", "D0002"],
    }


def test_merge_case_results_replaces_only_refreshed_intents_and_recounts():
    def case(intent_id, status):
        return {
            "id": intent_id,
            "status": status,
            "constraint_violations": 0,
            "tool_calls": 1,
            "latency_ms": 1000,
            "estimated_cost": None,
            "timings": [],
        }

    base = {
        "complete": True,
        "planned": 2,
        "created_at": "original",
        "summary": {"currency": "USD"},
        "cases": [case(1, "fail"), case(2, "review")],
    }
    refreshed = {
        "complete": True,
        "planned": 1,
        "created_at": "refreshed",
        "cases": [case(1, "pass")],
    }

    result = merge_case_results(base, refreshed)

    assert [item["status"] for item in result["cases"]] == ["pass", "review"]
    assert result["summary"]["passed"] == 1
    assert result["summary"]["needs_review"] == 1
    assert result["last_refreshed_intent_ids"] == [1]


def test_merge_case_results_requires_complete_runs_and_matching_intents():
    complete_base = {
        "complete": True,
        "planned": 1,
        "cases": [{"id": 1, "status": "review"}],
        "summary": {},
    }
    incomplete_refresh = {"complete": False, "planned": 1, "cases": []}
    unknown_refresh = {
        "complete": True,
        "planned": 1,
        "cases": [{"id": 2, "status": "pass"}],
    }

    with pytest.raises(ValueError, match="targeted evaluation must be complete"):
        merge_case_results(complete_base, incomplete_refresh)
    with pytest.raises(ValueError, match="already exist"):
        merge_case_results(complete_base, unknown_refresh)
