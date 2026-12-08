# doco-cd-ui development tasks. Local tooling runs inside the uv environment;
# the dev stack runs via docker compose (compose.yaml).
UV ?= uv

.PHONY: help sync test lint format format-check check up down logs seed clean

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

sync: ## Create .venv with all dependencies (incl. dev group)
	$(UV) sync

test: ## Run the tests; select some with TEST=, e.g. make test TEST=tests/test_views.py
	$(UV) run pytest -q $(TEST)

lint: ## Lint with ruff
	$(UV) run ruff check .

format: ## Format with ruff
	$(UV) run ruff format .

format-check: ## Check formatting without changing files
	$(UV) run ruff format --check .

check: lint format-check test ## Run all CI checks (lint, format check, tests)

up: ## Start the dev stack in the background (UI with live reload on http://localhost:8080)
	docker compose up -d --build

down: ## Stop the dev stack
	docker compose down

logs: ## Tail dev stack logs
	docker compose logs -f

seed: ## Commit dev/sample-stack/ so doco-cd redeploys the sample stack
	docker compose up seed

clean: ## Stop the stack and remove volumes, the sample deployment, caches, and .venv
	docker compose down -v 2>/dev/null || true
	docker compose -p doco-ui-sample down -v 2>/dev/null || true
	rm -rf .venv .pytest_cache .ruff_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +