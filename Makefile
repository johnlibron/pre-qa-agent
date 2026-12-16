# Common tasks. Run `make help` to list them.
SHELL := /bin/bash
.DEFAULT_GOAL := help

-include .env
export

API_PORT ?= 8200
WEB_PORT ?= 3200
VENV := backend/.venv
OLLAMA_MODEL ?= qwen2.5:7b

.PHONY: help up ollama evals logs down reset api-setup classifier-model api api-test api-lint review web-setup web web-test web-lint web-ci e2e

help: ## List available tasks
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

up: ## Build and run the API and web app in Docker
	docker compose up -d --build --wait
	@echo "Web: http://localhost:$(WEB_PORT)  API docs: http://localhost:$(API_PORT)/docs"

logs: ## Follow logs from the Docker stack
	docker compose logs -f

ollama: ## Start the local Ollama judge in Docker and pull OLLAMA_MODEL (default qwen2.5:7b, ~4.7 GB)
	docker compose --profile ollama up -d --wait ollama
	docker compose exec ollama ollama pull $(OLLAMA_MODEL)
	@echo "Set PREQA_MODEL=ollama:$(OLLAMA_MODEL) and COMPOSE_PROFILES=ollama in .env, then: make up"

evals: ## Model rule tests for the LLM rules: make evals JUDGE=ollama:qwen2.5:7b RUNS=3 (default: PREQA_MODEL)
	cd backend && .venv/bin/python -m app.evals $(if $(JUDGE),--judge $(JUDGE)) --runs $(or $(RUNS),3)

down: ## Stop the containers
	docker compose down

reset: ## Stop the containers and delete saved runs and edited reports
	docker compose down -v

# ---------- Backend (FastAPI) ----------

api-setup: ## Create the Python virtualenv and install packages
	python3.12 -m venv $(VENV)
	$(VENV)/bin/pip install -r backend/requirements-dev.txt

classifier-model: ## Download the text classifier's NLI model (~250 MB) for local runs
	cd backend && .venv/bin/python -m app.download_model

api: ## Run the API with reload on API_PORT (default 8200)
	cd backend && WEB_ORIGINS=http://localhost:$(WEB_PORT) .venv/bin/uvicorn app.main:app --reload --port $(API_PORT)

api-test: ## Run pytest
	cd backend && .venv/bin/pytest

api-lint: ## Run ruff (lint and format check)
	cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .

review: ## Review a report from the command line: make review REPORT=EXP-1002 (or a path to a JSON file)
	cd backend && .venv/bin/python -m app.cli $(REPORT)

# ---------- Frontend (Next.js) ----------

web-setup: ## Install web dependencies and create frontend/.env.local
	cd frontend && npm ci && (test -f .env.local || cp .env.example .env.local)

web: ## Run the Next.js dev server on WEB_PORT (default 3200)
	cd frontend && npx next dev -p $(WEB_PORT)

web-test: ## Run Jest + React Testing Library
	cd frontend && npm test

web-lint: ## Run ESLint and the TypeScript checker
	cd frontend && npm run lint && npm run typecheck

web-ci: web-lint web-test ## Every frontend check, plus a production build
	cd frontend && npm run build

# ---------- End-to-end (Playwright) ----------

e2e: ## Run the Playwright tests (starts the API and a production web build if not running)
	cd frontend && npx playwright install chromium && npm run e2e
