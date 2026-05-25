PYTHON     := .venv/bin/python
PIP        := .venv/bin/pip
UVICORN    := .venv/bin/uvicorn
ALEMBIC    := PYTHONPATH=. .venv/bin/alembic
APP        := app.main:app

.DEFAULT_GOAL := help

# ── Setup ────────────────────────────────────────────────────────────────────

.PHONY: install
install: ## Create venv and install dependencies
	python3 -m venv .venv
	$(PIP) install --upgrade pip -q
	$(PIP) install -r requirements.txt
	@echo "Done. Activate with: source .venv/bin/activate"

.PHONY: env
env: ## Copy .env.example → .env (skips if .env already exists)
	@test -f .env && echo ".env already exists, skipping." || (cp .env.example .env && echo "Created .env from .env.example")

# ── Dev server ───────────────────────────────────────────────────────────────

.PHONY: dev
dev: ## Run dev server with hot reload (port 8000)
	$(UVICORN) $(APP) --reload --host 0.0.0.0 --port 8000

.PHONY: run
run: ## Run production-style server (no reload)
	$(UVICORN) $(APP) --host 0.0.0.0 --port 8000

# ── Database ─────────────────────────────────────────────────────────────────

.PHONY: db-create
db-create: ## Create the 'edutrack' PostgreSQL database + enable uuid-ossp
	createdb edutrack 2>/dev/null || echo "Database 'edutrack' already exists"
	psql -d edutrack -c 'CREATE EXTENSION IF NOT EXISTS "uuid-ossp";' -q
	@echo "Database ready."

.PHONY: db-drop
db-drop: ## Drop the 'edutrack' database (DESTRUCTIVE)
	@read -p "Drop database 'edutrack'? [y/N] " confirm && [ "$$confirm" = "y" ] || (echo "Aborted." && exit 1)
	dropdb --if-exists edutrack
	@echo "Database dropped."

.PHONY: db-reset
db-reset: db-drop db-create migrate ## Drop, recreate, and re-migrate (DESTRUCTIVE)

# ── Alembic ──────────────────────────────────────────────────────────────────

.PHONY: migrate
migrate: ## Apply all pending migrations (alembic upgrade head)
	$(ALEMBIC) upgrade head

.PHONY: rollback
rollback: ## Roll back one migration (alembic downgrade -1)
	$(ALEMBIC) downgrade -1

.PHONY: migration
migration: ## Generate a new migration. Usage: make migration msg="your message"
	@test -n "$(msg)" || (echo "Usage: make migration msg=\"your message\"" && exit 1)
	$(ALEMBIC) revision --autogenerate -m "$(msg)"

.PHONY: db-history
db-history: ## Show migration history
	$(ALEMBIC) history --verbose

.PHONY: db-current
db-current: ## Show current migration revision in DB
	$(ALEMBIC) current

.PHONY: db-heads
db-heads: ## Show latest available migration heads
	$(ALEMBIC) heads

# ── Checks ───────────────────────────────────────────────────────────────────

.PHONY: check-db
check-db: ## Verify DB connection and list tables
	@psql -d edutrack -c "\dt" 2>&1 || echo "Could not connect to database."

.PHONY: check-models
check-models: ## Import all models and print their table names (smoke test)
	$(PYTHON) -c "import app.models; from app.models.base import Base; print('Tables detected:'); [print(' -', t) for t in Base.metadata.tables]"

.PHONY: health
health: ## Hit the /health endpoint (server must be running)
	curl -s http://localhost:8000/health | python3 -m json.tool

# ── Cleanup ──────────────────────────────────────────────────────────────────

.PHONY: clean
clean: ## Remove .venv, __pycache__, and .pyc files
	rm -rf .venv
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete
	@echo "Cleaned."

# ── Help ─────────────────────────────────────────────────────────────────────

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'
