.PHONY: install dev-backend dev-frontend gen-api lint test build serve

install:
	cd backend && uv sync
	cd frontend && npm ci

# Run these two in separate terminals during development.
dev-backend:
	cd backend && uv run uvicorn cdeck.main:app --reload --host 127.0.0.1 --port 8420 --timeout-graceful-shutdown 5

dev-frontend:
	cd frontend && npm run dev

# Regenerate frontend API types (backend must be running).
gen-api:
	cd frontend && npm run gen:api

lint:
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd frontend && npm run lint

test:
	cd backend && uv run pytest
	cd frontend && npm test

build:
	cd frontend && npm run build

# Production-style: one process serving the API and the built frontend.
serve: build
	cd backend && uv run cdeck
