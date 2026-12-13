# Measured results

Synthetic grouping evaluation; existing incidents may affect results. Scenarios for the same service overlap in time, testing whether the window merges distinct causes.

Command: `python scripts/eval.py --base-url http://127.0.0.1:8011`

- Alerts: 200
- Scenario labels: 10
- Predicted incidents: 10
- Pairwise precision: 1.000
- Pairwise recall: 1.000
- Mean webhook latency per scenario: 59.9 ms

These are synthetic grouping results, not measurements of root-cause accuracy, grounding, or draft latency.
