# Evaluation

`python scripts/simulate.py` generates ten fictional scenarios, each with 20 alerts, at `sample_data/alerts.json`. `python scripts/eval.py` posts those batches to a running local application and writes observed grouping scores to `docs/results.md`. Use an empty test database: the script inserts alerts and existing incidents affect results. The API must return one incident entry per input alert, in input order, under the C-3 contract; otherwise evaluation stops rather than inventing a result.

Pairwise precision is the fraction of pairs assigned to the same incident that belong to the same labeled scenario. Pairwise recall is the fraction of pairs from the same scenario assigned to the same incident. The scenarios overlap in time by design, so the same-service time window can merge distinct causes and reduce precision. These scores evaluate grouping only. Root-cause accuracy, citation grounding and time to draft require the agent and are not implemented by this script.

The scenario cause labels are `db_pool_size_lowered`, `payment_gateway_url_invalid`, `payment_timeout_too_low`, `database_connections_leaked`, `search_index_missing`, `search_cache_disabled`, `search_memory_limit_low`, `smtp_hostname_invalid`, `queue_worker_disabled`, and `webhook_timeout_low`. They describe synthetic examples, not real incidents.

The scenario manifest retains the full 40-character Git commit SHA. The Git MCP server returns a seven-character SHA in `recent_commits`, so any future evaluation matching a cited commit must compare the seven-character prefix. This assumes the simulator's small repository has no colliding prefixes; do not generalize that assumption to arbitrary repositories.

## Agent-run scoring

`python scripts/eval_agent.py path/to/runs.json` scores exported runs; it does not run the agent. Export a JSON list with one object per scenario:

```json
[{"scenario_id":"s01", "predicted_cause_label":"db_pool_size_lowered", "tool_outputs":["recorded tool output text"], "draft":{"likely_causes":[{"evidence":[{"quote":"recorded tool output text"}]}]}, "draft_latency_ms":1250}]
```

The cause label is compared exactly against the synthetic scenario label. Use an explicit, documented mapping from the model's top cause to that label when producing the export; do not infer a match from a cited commit alone. Each nonempty evidence quote is checked as a substring of the exported tool outputs. The output includes the number scored, exact matches, citations, grounded citations and median recorded latency. An empty run set produces counts of zero and an undefined latency rather than a fabricated success rate. These scores are unavailable until actual agent runs are exported.
