# Evaluation

`python scripts/simulate.py` generates ten fictional scenarios, each with 20 alerts, at `sample_data/alerts.json`. `python scripts/eval.py` posts those batches to a running local application and writes observed grouping scores to `docs/results.md`. Use an empty test database: the script inserts alerts and existing incidents affect results. The API must return one incident entry per input alert, in input order, under the C-3 contract; otherwise evaluation stops rather than inventing a result.

Pairwise precision is the fraction of pairs assigned to the same incident that belong to the same labeled scenario. Pairwise recall is the fraction of pairs from the same scenario assigned to the same incident. The scenarios overlap in time by design, so the same-service time window can merge distinct causes and reduce precision. These scores evaluate grouping only. Root-cause accuracy, citation grounding and time to draft require the agent and are not implemented by this script.

The scenario cause labels are `db_pool_size_lowered`, `payment_gateway_url_invalid`, `payment_timeout_too_low`, `database_connections_leaked`, `search_index_missing`, `search_cache_disabled`, `search_memory_limit_low`, `smtp_hostname_invalid`, `queue_worker_disabled`, and `webhook_timeout_low`. They describe synthetic examples, not real incidents.

The scenario manifest retains the full 40-character Git commit SHA. The Git MCP server returns a seven-character SHA in `recent_commits`, so any future evaluation matching a cited commit must compare the seven-character prefix. This assumes the simulator's small repository has no colliding prefixes; do not generalize that assumption to arbitrary repositories.
