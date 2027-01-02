.PHONY: install dev-backend dev-frontend gen-api lint test test-full build serve site site-build site-media

install:
	cd backend && uv sync
	cd frontend && npm ci
	# The browser of the browser tests (docs/testing.md#browser-tests).
	cd frontend && npx playwright install chromium

# Run these two in separate terminals during development.
dev-backend:
	cd backend && uv run uvicorn cdeck.main:app --reload --host 127.0.0.1 --port 8420 --timeout-graceful-shutdown 5

dev-frontend:
	cd frontend && npm run dev

# Regenerate frontend API types (backend must be running).
gen-api:
	cd frontend && npm run gen:api

lint:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run ty check
	cd frontend && npm run lint

# The backend's fast tests, and the frontend's (docs/testing.md).
test:
	cd backend && uv run pytest
	cd frontend && npm test

# Every test. Waits for any other run of heavy tests on this machine.
test-full:
	cd backend && uv run pytest --full
	cd frontend && npm test
	cd frontend && npm run test:browser

build:
	cd frontend && npm run build

# Production-style: one process serving the API and the built frontend.
serve: build
	cd backend && uv run cdeck

# The public docs site (website/): a preview that follows your edits, and the published build.
site:
	cd website && npm ci && npm run dev

site-build:
	cd website && npm ci && npm run build

# The public docs' stills and videos, from the Pantry sample Project in a throwaway cdeck.
# ONLY=steps/gate remakes one shot.
site-media: build
	ONLY="$(ONLY)" sh website/media/make.sh
