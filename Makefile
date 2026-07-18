.PHONY: \
	deploy up up-detached down reset-data logs ps \
	backend-sync backend-check backend-test backend-integration \
	frontend-install frontend-check frontend-e2e \
	evaluation compose-check observability-up observability-down

OBSERVABILITY_COMPOSE = docker compose -f compose.yaml -f infra/docker-compose.observability.yml --profile observability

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

frontend-install:
	cd frontend && npm ci

frontend-check: frontend-install
	cd frontend && npm run lint && npm run typecheck && npm run build

frontend-e2e: frontend-install
	cd frontend && npx playwright install chromium && npm run test:e2e

evaluation:
	python3 evaluation/run_evaluation.py --validate-only

compose-check:
	docker compose config -q

observability-up:
	$(OBSERVABILITY_COMPOSE) up --build

observability-down:
	$(OBSERVABILITY_COMPOSE) down --remove-orphans
