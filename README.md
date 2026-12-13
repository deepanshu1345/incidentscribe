# IncidentScribe

IncidentScribe is a work-in-progress on-call assistant. Its alert API groups Alertmanager-style alerts into incidents; the planned agent will gather logs and recent changes, draft a report, and ask a human to review it before finalization.

## Current status

The PostgreSQL-backed alert API, simulator, logs and Git MCP servers, and grouping evaluation are implemented. The agent, review endpoints and dashboard integration are still being built. Do not treat this repository as a complete incident-management system.

## Run the current implementation

Requirements: Python 3.12, `uv`, Git, and Docker with Compose.

```bash
uv sync --all-extras
docker compose up -d db
uv run alembic upgrade head
uv run python scripts/simulate.py
uv run uvicorn incidentscribe.api.main:app --reload
```

Open `http://127.0.0.1:8000/` for the dashboard or `http://127.0.0.1:8000/docs` for the API. PostgreSQL is exposed locally on port `55432`. In a second terminal, post the generated alert batches and measure grouping:

```bash
uv run python scripts/eval.py
# Alternatively, generate the fixtures and evaluate them together:
make demo
```

The evaluation writes `docs/results.md` and inserts synthetic alerts into the configured database. Use a fresh test database for comparable measurements. The simulator creates synthetic logs and a Git repository under `sample_data/`; it refuses to replace directories it did not generate.

The current database test fixture recreates tables, so run it only against a dedicated test database. Create one once and set `DATABASE_URL` for the test process:

```bash
docker compose exec -T db createdb -U incident incidentscribe_test
DATABASE_URL=postgresql+asyncpg://incident:incident@localhost:55432/incidentscribe_test uv run pytest -q
```

The `createdb` command is only needed once. No LLM API key is required for the current tests.

## Architecture and limitations

```mermaid
flowchart LR
    A[Alertmanager / simulator] --> B[FastAPI]
    B --> C[(PostgreSQL)]
    B --> D[Agent workflow: planned]
    D --> E[Logs MCP server]
    D --> F[Git MCP server]
    D --> G[Human review: planned]
```

See [architecture](docs/architecture.md), [evaluation](docs/eval.md), and [measured results](docs/results.md). The grouping rule joins alerts from the same service within a time window, but only when the incoming alert looks related to one the incident has already seen. An earlier version used the window alone and merged independent incidents. Results are local synthetic measurements, not production reliability claims.

The full target specification is in [the project plan](docs/spec.md).

## License

MIT
