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


def main() -> None:
    parser = argparse.ArgumentParser(prog="cura")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("seed-demo-users")
    subparsers.add_parser("run-ingestion-worker")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(service_name=settings.otel_service_name, environment=settings.environment)
    if args.command == "seed-demo-users":
        seed_demo_users()
    if args.command == "run-ingestion-worker":
        run_worker()


if __name__ == "__main__":
    main()
