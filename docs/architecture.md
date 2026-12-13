# IncidentScribe architecture

This is the target architecture. The simulator and evidence tools exist; the rest is under development. See the board for current status.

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

Grouping is deterministic; investigation is planned as a bounded agent workflow. The logs and git tools use synthetic evidence in the local demo. Human approval is intended to precede finalization. Database persistence, MCP transport integration, review, and checkpoint recovery still need end-to-end verification.
