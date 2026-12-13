# IncidentScribe

Target role: AI Backend Engineer / Agentic AI Engineer
One line: an on-call helper agent that groups duplicate alerts, pulls the related logs and recent code changes through MCP tools, and drafts an incident summary. Nothing gets filed until a human approves.

## 1. Problem

On-call engineers get flooded with repeated alerts and spend the first 20-30 minutes of an incident collecting logs and recent deploys by hand, then writing the incident note. IncidentScribe does the collecting and drafting, and keeps a human in charge of the decision.

## 2. Scope of version 1

In scope:
- Take in alerts through a webhook (JSON, shaped like Prometheus Alertmanager's payload).
- Group duplicate alerts into one incident.
- An agent that calls MCP tools to read logs and recent git commits for the affected service.
- A structured incident draft: summary, timeline, likely causes with evidence, suggested next steps.
- An approve/reject step in a simple web page. On approve, save the incident report and (optionally) open a GitHub issue.
- Timeouts, retries and a step budget on every tool and LLM call.

Out of scope for v1: auto-remediation, real Kubernetes, paging integrations.

## 3. Stack (decided)

| Part | Choice |
|------|--------|
| API + web page | FastAPI, Jinja2 templates, HTMX for approve/reject buttons |
| Agent | LangGraph (StateGraph) with `interrupt()` for human approval |
| Agent state | `langgraph-checkpoint-postgres` (PostgresSaver), so a paused incident survives a restart |
| Tools | MCP via the official Python SDK (`mcp`, FastMCP). Two MCP servers: `logs` and `git` |
| Retries | `tenacity` (exponential backoff + jitter), `asyncio.timeout` for hard timeouts |
| DB | PostgreSQL 16 + SQLAlchemy async |
| LLM | Claude (default), OpenAI and Gemini as fallbacks, `FakeLLM` in tests |
| Structured output | Pydantic models, validated. One repair retry on invalid JSON |

## 4. Architecture

```mermaid
flowchart LR
  A[Alert simulator / Alertmanager] -->|POST /alerts| B[FastAPI]
  B --> C[(Postgres: alerts, incidents)]
  B --> D[Grouper]
  D -->|new incident| E[LangGraph agent]
  E <-->|MCP stdio| F[logs MCP server]
  E <-->|MCP stdio| G[git MCP server]
  E --> H[Draft]
  H --> I{Human approves?}
  I -->|approve| J[Save report / GitHub issue]
  I -->|reject + note| E
```

## 5. Folder structure

```
incidentscribe/
  src/incidentscribe/
    api/            # routes: alerts, incidents, ui
    grouping/       # fingerprint + window logic
    agent/          # graph.py, nodes.py, state.py, prompts.py
    mcp_servers/
      logs_server.py
      git_server.py
    llm/            # clients + fallback + FakeLLM
    db/             # models, session, migrations
    templates/
  scripts/
    simulate.py     # generates realistic alert storms + log files
    eval.py         # runs the eval set
  sample_data/
    logs/<service>/app.log
    repo/           # small git repo with seeded "bad" commits
  tests/
```

## 6. Data model

- `alerts(id, fingerprint, service, alertname, severity, message, labels jsonb, starts_at, received_at, incident_id)`
- `incidents(id, service, status[open|drafting|awaiting_approval|approved|rejected], first_seen, last_seen, alert_count, draft jsonb, final_report text, approved_by, approved_at)`
- `tool_calls(id, incident_id, tool, args jsonb, duration_ms, status[ok|timeout|error], attempt, created_at)`, for observability and debugging

## 7. Core logic

### 7.1 Grouping (deterministic, no LLM)
1. Normalise the alert message: lowercase, replace numbers, UUIDs, IPs and hex IDs with placeholders (regex).
2. `fingerprint = sha256(service + alertname + normalised_message)`.
3. If an open incident for the same service has the same fingerprint, or any alert within the last 10 minutes, attach to it. Otherwise create a new incident.
4. Debounce: start the agent 30 seconds after the first alert, so the storm settles (configurable).

### 7.2 MCP tools
`logs` server:
- `search_logs(service, query, since_minutes=30, limit=200)` returns matching lines
- `error_summary(service, since_minutes=30)` returns top error messages with counts

`git` server (GitPython):
- `recent_commits(service_path, since_hours=24)` returns sha, author, message, files
- `show_diff(sha, max_lines=200)` returns the diff, truncated

Every tool output is truncated to a size limit before going to the LLM.

### 7.3 Agent graph (LangGraph)
Nodes:
1. `collect_context`: call `error_summary` and `recent_commits` in parallel.
2. `investigate`: LLM decides up to N extra tool calls (e.g. `search_logs` for a specific error, `show_diff` for a suspicious commit). Hard step budget: max 6 tool calls.
3. `draft`: LLM writes an `IncidentDraft` (Pydantic): `summary`, `impact`, `timeline[]`, `likely_causes[{cause, evidence[], confidence}]`, `next_steps[]`. Every cause must cite evidence: a log line or a commit sha.
4. `validate`: reject causes whose evidence isn't found in the collected tool outputs (simple grounding check), then re-draft once.
5. `human_review`: `interrupt()`. The web page shows the draft with approve / reject-with-note.
6. `finalize`: on approve, save the report and optionally open a GitHub issue. On reject, feed the note back to `draft` (max 2 loops).

### 7.4 Reliability rules
- Each MCP call: `asyncio.timeout(10s)`, 3 attempts with backoff, then mark the tool failed and continue with what's available.
- Each LLM call: 60 s timeout, fall back Claude → OpenAI → Gemini.
- Every tool call is logged in `tool_calls`.
- The graph is checkpointed in Postgres, so restarting the server mid-incident resumes at the same step.

## 8. API

- `POST /alerts`: Alertmanager-style payload; returns incident id
- `GET /incidents`, `GET /incidents/{id}`
- `POST /incidents/{id}/approve`
- `POST /incidents/{id}/reject` with `{note}`
- `GET /` simple dashboard (HTMX)

## 9. Demo data and evaluation

`scripts/simulate.py` builds 3 fake services (`payments`, `search`, `notifications`) with log files and a small git repo. It seeds 10 incident scenarios with a known root cause, for example:
- a commit lowering a DB pool size → connection timeout errors
- a config change with a wrong URL → 5xx from a dependency
- a memory leak → steadily rising OOM warnings

Each scenario sends 20-200 alerts, including near-duplicates.

`scripts/eval.py` measures:
- Grouping: alerts correctly grouped into their incident (precision/recall versus the scenario label).
- Root cause: does the top likely cause match the seeded cause? (exact label match)
- Grounding: share of cited evidence that exists in the tool outputs.
- Time from first alert to draft ready (p50).

Write all results to `docs/results.md`.

## 10. Tests

- Unit: normaliser, fingerprint, grouping window, evidence validator.
- Agent: run the graph with `FakeLLM` returning scripted tool calls, and assert the step budget and the interrupt happen.
- Reliability: an MCP tool that sleeps past the timeout → retried 3 times, then marked failed, and the graph still finishes.
- Restart: interrupt the graph, create a new app instance, resume from the checkpoint.

## 11. One-day build plan

| Hours | Work |
|-------|------|
| 0-1 | Repo, uv, docker-compose (Postgres), FastAPI skeleton, CI |
| 1-2 | `simulate.py`: services, logs, seeded git repo |
| 2-3 | Alerts endpoint, normaliser, grouping, tests |
| 3-4.5 | The two MCP servers and their tests |
| 4.5-6.5 | LangGraph graph: collect, investigate, draft, validate, with FakeLLM tests |
| 6.5-7.5 | Interrupt + approve/reject page with HTMX, Postgres checkpointer |
| 7.5-8.5 | Timeouts, retries, tool_calls logging |
| 8.5-10 | eval.py, results.md, README with GIF |

## 12. Resume bullets (fill in only measured numbers)

- Built IncidentScribe, an on-call agent in LangGraph that reads logs and recent commits through two MCP tool servers and drafts incident reports that a human approves before anything is filed.
- Grouped alert storms into incidents by message fingerprint and time window, cutting [measured N] alerts to [measured M] incidents in a 10-scenario test set.
- Added timeouts, retries and a 6-call step budget to every tool and LLM call, with state saved in Postgres so a paused incident resumes after a restart.
- The top suggested cause matched the seeded cause in [measured X] of 10 scenarios.

## 13. Interview prep (answer these out loud)

1. Why MCP instead of plain function calling?
2. How do you stop the agent from looping or calling tools forever?
3. What happens if the logs tool times out halfway through?
4. How do you know the LLM's "likely cause" isn't made up?
5. Why group alerts without an LLM?
6. How would this scale to 50 services and 10,000 alerts an hour?
7. Why is human approval required, and where would you allow automation later?

## 14. Stretch goals

- Real Prometheus + Alertmanager in docker-compose.
- Similar-past-incident search with pgvector.
- Slack notification with approve buttons.
