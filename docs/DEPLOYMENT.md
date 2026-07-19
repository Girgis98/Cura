# Deployment guide

Primary path for evaluators and private demos: Docker Compose from the
repository root.

## Prerequisites

- Docker Engine and the Docker Compose plugin
- Optional: an NVIDIA GPU and the NVIDIA Container Toolkit for local model profiles
- Optional for local development without Compose-only verification: Python 3.11,
  [uv](https://docs.astral.sh/uv/), and Node.js 20+

## Quick start

```bash
cp .env.example .env
# Edit .env for secrets and optional local-runtime profiles.
make deploy
```

`make deploy` reconciles Compose profiles from `.env`, builds images, starts
health-checked services in the background, and removes containers for disabled
profiles.

Interactive equivalent:

```bash
docker compose up --build
```

## Services and ports

| Service | Address | Notes |
| --- | --- | --- |
| Next.js UI | http://localhost:3000 | Patient, agent, and admin surfaces |
| FastAPI | http://localhost:8000 | OpenAPI at `/docs` |
| Liveness / readiness | `/health/live`, `/health/ready` | |
| Prometheus metrics | `/metrics` | Application metrics only |

PostgreSQL, document storage, and local model endpoints stay on the Compose
network and are not published to the host by default.

## Configuration

Copy `.env.example` to `.env` only when overriding defaults. Important variables:

| Variable | Purpose |
| --- | --- |
| `CURA_ENVIRONMENT` | Use `development` for seeded demo users |
| `CURA_SEED_DEMO_USERS` | Seeds synthetic demo accounts when true |
| `CURA_JWT_SECRET_KEY` | Required outside development; ≥32 random characters |
| `CURA_CREDENTIAL_ENCRYPTION_KEY` | Required before persisting cloud-provider secrets |
| `CURA_LOCAL_RUNTIME_ALLOWLIST` | Which local runtimes Admin may configure |
| `COMPOSE_PROFILES` | Which Compose profiles to start (for example `ollama`) |
| `CURA_UV_EXTRAS` | Optional `--extra local-ml` for native Hugging Face |

Never commit `.env`. Provider credentials belong only in encrypted backend
storage after encryption is configured.

## Migrations and health

The backend container runs Alembic migrations on startup. Confirm readiness:

```bash
curl -fsS http://localhost:8000/health/ready
docker compose ps
```

## Local LLM and embedding options

Local runtimes are deployment-managed through `.env` and Compose profiles. The
browser never receives Docker-socket access. Supported optional profiles include
Ollama, Infinity, and fixed vLLM role services. See the root README section
“Deployment-managed local runtimes” for model defaults and GPU notes.

## Persistence and cleanup

Compose volumes preserve the database, uploaded documents, and local model
caches across restarts.

```bash
make down          # stop; keep volumes
make reset-data    # destructive: remove local volumes
```

## Observability overlay

Optional OpenTelemetry collector and Prometheus:

```bash
docker compose \
  -f compose.yaml \
  -f infra/docker-compose.observability.yml \
  --profile observability up --build
```

Details: [observability.md](observability.md).

## Production considerations

The Compose stack is a private-deployment demonstration. Before real sensitive
data, plan for managed identity/OIDC and MFA, secret management, malware
scanning, backups and restore drills, network controls, and a formal
privacy/security review. Cura makes no HIPAA, GDPR, or other compliance claim.
