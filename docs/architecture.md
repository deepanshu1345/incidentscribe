# IncidentScribe architecture

This describes the local demonstration. The deterministic demo answerer is not a language model, and the dashboard is intended for local use.

```mermaid
flowchart LR
    simulator[Alert simulator] --> api[FastAPI alert ingestion]
    api --> db[(PostgreSQL incidents and alerts)]
    api --> agent[LangGraph incident agent]
    agent --> logs[Logs MCP server]
    agent --> git[Git MCP server]
    logs --> logfiles[Synthetic service logs]
    git --> history[Synthetic Git repository]
    agent --> review[Human review]
    review -->|approve| report[Saved report]
    review -->|reject with note| agent
```

Grouping is deterministic and investigation has a bounded tool-call budget. The local demo uses synthetic logs and Git data. The review workflow requires approval before a final report is saved; a synthetic local run verified that a paused review can resume after restarting the application. These checks do not establish production reliability or root-cause accuracy.
