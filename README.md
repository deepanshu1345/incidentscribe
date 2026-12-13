# IncidentScribe

An on-call helper agent. It groups duplicate alerts into one incident, pulls the
related logs and recent code changes through MCP tool servers, and drafts an
incident summary. Nothing is filed until a human approves it.

> Status: in progress. This README is a stub — real run instructions, the
> architecture diagram and measured results land with task X8.

## Why

During an incident the first 20-30 minutes go on collecting logs and recent
deploys by hand, then writing the note. IncidentScribe does the collecting and
the drafting. The engineer still makes the call.

## Stack

Python 3.12, FastAPI, LangGraph, MCP (official Python SDK), PostgreSQL 16 +
SQLAlchemy async, HTMX for the review page. Tests run without any API keys.

## Running it

```bash
cp .env.example .env
docker compose up -d db
make install && make migrate
make dev
```


## License

MIT
