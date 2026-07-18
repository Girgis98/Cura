.PHONY: \
	deploy up up-detached down reset-data logs ps \
	backend-sync backend-check backend-test backend-integration \
	frontend-node-check frontend-install frontend-check frontend-e2e frontend-all-container \
	evaluation docs-check compose-check architecture-check test-all observability-up observability-down

OBSERVABILITY_COMPOSE = docker compose -f compose.yaml -f infra/docker-compose.observability.yml --profile observability
PLAYWRIGHT_TEST_IMAGE = mcr.microsoft.com/playwright:v1.61.1-noble
PLAYWRIGHT_TEST_RUN = docker run --rm --init --ipc=host --user "$(shell id -u):$(shell id -g)" -e HOME=/tmp -v "$(CURDIR)/frontend:/work" -w /work $(PLAYWRIGHT_TEST_IMAGE)

# The deployment entrypoint. Docker Compose consumes COMPOSE_PROFILES and all
# model/runtime settings from .env, then converges the stack to that state.
deploy:
	@test -f .env || { echo "Missing .env; copy .env.example and configure deployment settings."; exit 1; }
	docker compose --env-file .env up --build --detach --remove-orphans

up:
	docker compose up --build

up-detached:
	docker compose up --build --detach

down:
	docker compose down --remove-orphans

reset-data:
	$(OBSERVABILITY_COMPOSE) down --volumes --remove-orphans

logs:
	docker compose logs --follow

ps:
	docker compose ps

backend-sync:
	cd backend && uv sync --frozen --all-groups

backend-check: backend-sync
	cd backend && uv run ruff check .
	cd backend && uv run ruff format --check .
	cd backend && uv run mypy app
	cd backend && uv run pytest -q
	cd backend && uv run pip-audit

backend-test:
	cd backend && uv run pytest -q

backend-integration:
	cd backend && CURA_RUN_TESTCONTAINERS=1 uv run pytest -q tests/integration

frontend-node-check:
	@node -e 'const major = Number(process.versions.node.split(".")[0]); if (major < 20) { console.error("Node.js 20+ is required for frontend checks; current version: " + process.version); process.exit(1); }'

frontend-install: frontend-node-check
	cd frontend && npm ci

frontend-check: frontend-install
	cd frontend && npm run lint && npm run typecheck && npm run build

frontend-e2e: frontend-install
	cd frontend && npx playwright install chromium && npm run test:e2e

# A Node 20+/browser-contained aggregate for `make test-all`. It keeps the
# full suite reproducible even when the host only has Docker installed.
frontend-all-container:
	$(PLAYWRIGHT_TEST_RUN) sh -lc 'npm ci && npm run lint && npm run typecheck && npm run build && npm run test:e2e'

evaluation:
	python3 evaluation/run_evaluation.py --validate-only

docs-check:
	python3 scripts/check_docs.py

architecture-check:
	@command -v sentrux >/dev/null || { echo "Sentrux is required; install the pinned project analysis tool before running this target."; exit 1; }
	sentrux check .

compose-check:
	@test -f .env || { echo "Missing .env; copy .env.example and configure deployment settings."; exit 1; }
	docker compose --env-file .env config -q

# Complete local verification: static analysis, unit and adversarial tests,
# PostgreSQL/pgvector Testcontainers integration, browser journeys, evaluation
# fixtures, and the effective Compose configuration from .env.
test-all: compose-check backend-check backend-integration frontend-all-container evaluation docs-check

observability-up:
	$(OBSERVABILITY_COMPOSE) up --build

observability-down:
	$(OBSERVABILITY_COMPOSE) down --remove-orphans
