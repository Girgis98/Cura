FROM ghcr.io/astral-sh/uv:0.11.7 AS uv

FROM python:3.11-slim

ARG CURA_UV_EXTRAS=""

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

WORKDIR /app

COPY --from=uv /uv /uvx /bin/
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project ${CURA_UV_EXTRAS}

RUN groupadd --system --gid 10001 cura \
    && useradd --system --uid 10001 --gid cura --create-home cura \
    && mkdir --parents /data/documents \
    && chown --recursive cura:cura /data

COPY --chown=cura:cura alembic ./alembic
COPY --chown=cura:cura app ./app
COPY --chown=cura:cura alembic.ini docker-entrypoint.sh ./

USER cura

EXPOSE 8000

ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
