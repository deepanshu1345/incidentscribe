import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "eval_agent", Path(__file__).resolve().parents[2] / "scripts" / "eval_agent.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_scores_recorded_citations_and_exact_labels():
    labels = [{"id": "s01", "cause_label": "db_pool_size_lowered"}]
    runs = [
        {
            "scenario_id": "s01",
            "predicted_cause_label": "db_pool_size_lowered",
            "tool_outputs": ["db pool exhausted", "commit abcdef1"],
            "draft": {
                "likely_causes": [
                    {
                        "evidence": [
                            {"quote": "db pool exhausted"},
                            {"quote": "made up"},
                            {"quote": ""},
                        ]
                    }
                ]
            },
            "draft_latency_ms": 120,
        }
    ]
    result = module.score_runs(labels, runs)
    assert result["root_cause_matches"] == 1
    assert result["citations"] == 3
    assert result["grounded_citations"] == 1
    assert result["draft_latency_p50_ms"] == 120


def test_rejects_unknown_and_duplicate_scenarios():
    labels = [{"id": "s01", "cause_label": "db"}]
    with pytest.raises(ValueError):
        module.score_runs(labels, [{"scenario_id": "s02"}])
    with pytest.raises(ValueError):
        module.score_runs(labels, [{"scenario_id": "s01"}, {"scenario_id": "s01"}])


@pytest.mark.parametrize("value", [-1, float("inf"), float("nan"), True])
def test_rejects_invalid_latency(value):
    with pytest.raises(ValueError):
        module.score_runs(
            [{"id": "s01", "cause_label": "db"}],
            [{"scenario_id": "s01", "draft_latency_ms": value}],
        )


def test_rejects_non_string_evidence():
    with pytest.raises(ValueError):
        module.score_runs(
            [{"id": "s01", "cause_label": "db"}],
            [
                {
                    "scenario_id": "s01",
                    "tool_outputs": ["db"],
                    "draft": {"likely_causes": [{"evidence": [{"quote": 123}]}]},
                }
            ],
        )
