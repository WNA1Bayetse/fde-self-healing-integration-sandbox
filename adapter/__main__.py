"""CLI entry point for the self-healing ETL adapter."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from adapter.pipeline import run_pipeline
from core_api.main import create_app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Clean, normalize, deduplicate, and sync legacy CSV orders to Core API.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/legacy_orders.csv"),
        help="Path to legacy CSV export (default: data/legacy_orders.csv).",
    )
    parser.add_argument(
        "--api-url",
        type=str,
        default="http://127.0.0.1:8000",
        help="Base URL of a running Core Ingestion API server.",
    )
    parser.add_argument(
        "--in-process",
        action="store_true",
        help="Run against an in-process FastAPI TestClient instead of an HTTP server.",
    )
    parser.add_argument(
        "--dlq",
        type=Path,
        default=Path("dead_letter_queue.json"),
        help="Output path for dead-letter queue JSON report.",
    )
    parser.add_argument(
        "--default-currency",
        type=str,
        default="USD",
        help="Fallback ISO-4217 currency code when rows omit currency (default: USD).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable INFO-level diagnostic logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.in_process:
        app = create_app()
        with TestClient(app) as client:
            report = run_pipeline(
                args.input,
                client,
                dlq_output_path=args.dlq,
                default_currency=args.default_currency,
            )
    else:
        with httpx.Client(base_url=args.api_url, timeout=10.0) as client:
            report = run_pipeline(
                args.input,
                client,
                dlq_output_path=args.dlq,
                default_currency=args.default_currency,
            )

    print(json.dumps(report.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
