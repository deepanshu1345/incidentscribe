import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "eval_script", Path(__file__).resolve().parents[2] / "scripts" / "eval.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class GroupingMetricsTests(unittest.TestCase):
    def test_merging_two_scenarios_reduces_precision(self):
        scores = module.pairwise_scores([("a", "1"), ("a", "1"), ("b", "1"), ("b", "1")])
        self.assertAlmostEqual(scores["precision"], 2 / 6)
        self.assertEqual(scores["recall"], 1)

    def test_splitting_scenario_reduces_recall(self):
        scores = module.pairwise_scores([("a", "1"), ("a", "1"), ("a", "2")])
        self.assertEqual(scores["precision"], 1)
        self.assertAlmostEqual(scores["recall"], 1 / 3)

    def test_no_pairs_is_undefined(self):
        scores = module.pairwise_scores([("a", "1")])
        self.assertIsNone(scores["precision"])
        self.assertIsNone(scores["recall"])


def test_historical_comparison_survives_current_result_refresh():
    previous = "# Results\n\nold numbers\n\n## Grouping comparison\n\nhistorical snapshot\n"
    assert module.preserve_comparison(previous) == (
        "\n## Grouping comparison\n\nhistorical snapshot\n"
    )
    assert module.preserve_comparison("# Results\nno comparison") == ""
