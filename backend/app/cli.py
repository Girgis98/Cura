from __future__ import annotations

import argparse

import structlog

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.ingestion.worker import run_worker
from app.services.auth import synchronize_demo_users


def seed_demo_users() -> None:
    settings = get_settings()
    if not settings.seed_demo_users:
        structlog.get_logger().info("seed.demo_users_skipped")
        return

    with SessionLocal.begin() as session:
        count = synchronize_demo_users(session, settings)
    structlog.get_logger().info("seed.demo_users_synchronized", count=count)


def warn_if_runtime_inactive() -> None:
    """Log a clear demo/setup guard when no patient-facing runtime is active."""

    from app.providers.service import patient_facing_assistant_status

    logger = structlog.get_logger()
    with SessionLocal() as session:
        status = patient_facing_assistant_status(session)
    if status.ready:
        logger.info(
            "assistant.runtime_ready",
            deployment_mode=status.deployment_mode,
            context_leaves_private_environment=status.context_leaves_private_environment,
        )
        return
    logger.warning(
        "assistant.runtime_not_ready",
        message=(
            "No active patient-facing runtime configuration. Complete Admin → Provider setup "
            "and activate a runtime before patient chat can answer knowledge questions."
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="cura")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("seed-demo-users")
    subparsers.add_parser("warn-runtime-status")
    subparsers.add_parser("run-ingestion-worker")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(service_name=settings.otel_service_name, environment=settings.environment)
    if args.command == "seed-demo-users":
        seed_demo_users()
    if args.command == "warn-runtime-status":
        warn_if_runtime_inactive()
    if args.command == "run-ingestion-worker":
        run_worker()


if __name__ == "__main__":
    main()
