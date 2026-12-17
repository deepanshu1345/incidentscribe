# IncidentScribe

IncidentScribe is a small on-call assistant that groups alert storms, gathers synthetic service logs and Git changes through MCP servers, and prepares an incident draft for human review. Approval is required before a final report is saved.

## Run locally

Requirements: Python 3.12, `uv`, Git and Docker with Compose.

```sh
uv sync --all-extras
docker compose up -d db
uv run alembic upgrade head
uv run python scripts/simulate.py
LLM_PROVIDER=demo uv run uvicorn incidentscribe.api.main:app --port 8000
```

Open http://127.0.0.1:8000/. In a second terminal, run `make demo` to send the first synthetic alert batch and prepare an incident for review. Select the incident on the page to inspect, approve, or reject the draft. You can also use http://127.0.0.1:8000/docs for the API.

The simulator rebuilds its own marked synthetic logs and Git repository and refuses to replace unmarked directories. It also rewrites `sample_data/alerts.json` and `sample_data/scenarios.json`; save changes to those files before regenerating. PostgreSQL is exposed locally on port 55432. The demo and evaluation write incidents to the configured database.

## What the demo proves

The `demo` answer backend fills a template from tool outputs; it is **not an LLM**. It exercises the tool and approval workflow without a paid API key. With a real provider configured, outputs are subject to the same evidence validation, but citation matching alone cannot prove a causal claim is correct. The dashboard has no authentication and is intended for local demonstration only.

A synthetic run verified draft creation, human approval after an application restart, and rejection followed by a revised draft. See [results](docs/results.md) and [evaluation](docs/eval.md) for the measured grouping behavior and its limits. The 10 scenarios and their logs are fictional; they do not demonstrate production reliability or real-world root-cause accuracy.

## Checks

```sh
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Tests use a separate disposable database. For the design and planned extensions, see [architecture](docs/architecture.md) and [the specification](docs/spec.md).

## License

MIT
