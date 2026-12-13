.PHONY: install up down migrate dev test lint fmt demo

install:
	uv sync

up:
	docker compose up -d db

down:
	docker compose down

migrate:
	uv run alembic upgrade head

dev:
	uv run uvicorn incidentscribe.api.main:app --reload

test:
	uv run pytest -q

lint:
	uv run ruff check . && uv run ruff format --check .

fmt:
	uv run ruff format . && uv run ruff check --fix .

demo:
	uv run python scripts/simulate.py --seed-all
	uv run python scripts/eval.py
