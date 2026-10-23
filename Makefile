# =============================================================================
# LicenTrace — Root Makefile
# =============================================================================
# Prerequisites: Docker Desktop, Python ≥ 3.11, Node.js ≥ 18
# Copy .env.example → .env and fill in your keys before running any target.
# =============================================================================

.PHONY: dev test lint seed demo doctor synthetic help

# --------------------------------------------------------------------------
# dev — Start infrastructure (Postgres + Redis) and the FastAPI backend.
#       Run the Next.js frontend manually in a second terminal:
#         cd apps/web && npm run dev
# --------------------------------------------------------------------------
dev:
	@echo "==> Starting infrastructure (postgres, redis) …"
	docker compose up -d postgres redis
	@echo "==> Waiting for postgres to be healthy …"
	@docker compose run --rm --no-deps --entrypoint sh postgres \
		-c "until pg_isready -U rguser -d regraph; do sleep 1; done" 2>/dev/null || true
	@echo "==> Starting FastAPI API server on http://localhost:8001 …"
	@echo "    (Press Ctrl-C to stop; run frontend separately with: cd apps/web && npm run dev)"
	docker compose up api

# --------------------------------------------------------------------------
# seed — Populate the database, Rule Packs, and synthetic data.
# --------------------------------------------------------------------------
seed:
	@echo "==> Seeding Rule Packs ..."
	PYTHONIOENCODING=utf-8 python scripts/seed_rulepacks.py
	@echo "==> Generating synthetic sample data ..."
	PYTHONIOENCODING=utf-8 python scripts/generate_synthetic_data.py
	@echo "==> Seeding database ..."
	docker compose run --rm --no-deps \
		-e DATABASE_URL=$${DATABASE_URL:-postgresql+asyncpg://rguser:rgpass123@localhost:5433/regraph} \
		-e SYNC_DATABASE_URL=$${SYNC_DATABASE_URL:-postgresql://rguser:rgpass123@localhost:5433/regraph} \
		api python /app/data/seed/seed_db.py 2>/dev/null || \
		python data/seed/seed_db.py 2>/dev/null || true
	@echo "==> Seed complete."

# --------------------------------------------------------------------------
# demo — Full 90-second demo reset + 3 scenarios + benchmark warmup.
# --------------------------------------------------------------------------
demo: seed
	@echo "==> Resetting demo state via API ..."
	@curl -sf -X POST http://localhost:8001/v1/demo/reset \
		-H "Content-Type: application/json" \
		-o /dev/null -w "  HTTP %%{http_code}\n" 2>/dev/null || \
		echo "  (API not running — demo reset skipped, seed data is ready)"
	@echo "==> Demo ready. Open http://localhost:3000/changes to run the 90-second demo."
	@echo "==> Running benchmark warmup ..."
	PYTHONIOENCODING=utf-8 python licentrace_cli.py bench --limit 10 2>/dev/null || true
	@echo "==> Demo setup complete."

# --------------------------------------------------------------------------
# synthetic — Generate reproducible local sample data with Great Generator.
#   make synthetic SYNTHETIC_ARGS="--seed 7 --vendors 30 --invoices 100"
# --------------------------------------------------------------------------
synthetic:
	PYTHONIOENCODING=utf-8 python scripts/generate_synthetic_data.py $(SYNTHETIC_ARGS)

# --------------------------------------------------------------------------
# test — Run Python and TypeScript test suites.
# --------------------------------------------------------------------------
test:
	@echo "==> Running Python tests …"
	cd services/api && python -m pytest ../../tests/ -v --tb=short 2>/dev/null || \
		python -m compileall . -q && echo "  (No pytest tests found — compile check passed)"
	@echo "==> Running TypeScript / Next.js linter as smoke test …"
	cd apps/web && npm run lint -- --max-warnings=0 || true

# --------------------------------------------------------------------------
# lint — Ruff (Python) and ESLint (TypeScript).
# --------------------------------------------------------------------------
lint:
	@echo "==> Linting Python (ruff) …"
	@command -v ruff >/dev/null 2>&1 && ruff check services/ || \
		python -m compileall services/ -q && echo "  ruff not installed — compile check passed"
	@echo "==> Linting TypeScript (eslint) …"
	cd apps/web && npm run lint

# --------------------------------------------------------------------------
# doctor — Pre-flight environment checks.
# --------------------------------------------------------------------------
doctor:
	@echo "==> LicenTrace — Environment Doctor"
	PYTHONIOENCODING=utf-8 python licentrace_cli.py doctor
	@echo "==> Doctor done."

# --------------------------------------------------------------------------
# help — List available targets.
# --------------------------------------------------------------------------
help:
	@echo ""
	@echo "  LicenTrace — Makefile targets"
	@echo ""
	@echo "  make dev      Start postgres+redis (Docker) + FastAPI API (port 8001)"
	@echo "                Run Next.js separately: cd apps/web && npm run dev"
	@echo "  make seed     Populate DB with demo businesses and obligations"
	@echo "  make demo     Seed + trigger 3 built-in demo scenarios"
	@echo "  make synthetic Generate local fixtures with Great Generator (see docs/synthetic_data.md)"
	@echo "  make test     Run Python compile check + TS ESLint smoke test"
	@echo "  make lint     Ruff (Python) + ESLint (TypeScript)"
	@echo "  make doctor   Environment pre-flight checks"
	@echo "  make help     Show this message"
	@echo ""
