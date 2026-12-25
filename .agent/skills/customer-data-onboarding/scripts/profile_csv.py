"""Zero-dependency CSV profiler for onboarding legacy customer exports."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

SENTINELS = frozenset(
    {"", "null", "none", "n/a", "na", "nan", "nil", "undefined", "-", "tbd"}
)


def profile_csv(path: Path, *, sample_limit: int = 5) -> dict[str, Any]:
    """Compute column completeness, sentinel counts, and sample values."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = list(reader.fieldnames or [])
        rows = list(reader)

    column_stats: dict[str, dict[str, Any]] = {}
    for col in columns:
        non_empty_samples: list[str] = []
        seen_samples: set[str] = set()
        sentinel_count = 0

        for row in rows:
            raw = (row.get(col) or "").strip()
            if raw.lower() in SENTINELS:
                sentinel_count += 1
            elif raw not in seen_samples and len(non_empty_samples) < sample_limit:
                seen_samples.add(raw)
                non_empty_samples.append(raw)

        column_stats[col] = {
            "missing_or_sentinel_count": sentinel_count,
            "completeness_pct": (
                round(((len(rows) - sentinel_count) / len(rows)) * 100, 1)
                if rows
                else 0.0
            ),
            "sample_values": non_empty_samples,
        }

    order_id_counts = Counter(
        (row.get("order_id") or "").strip()
        for row in rows
        if (row.get("order_id") or "").strip().lower() not in SENTINELS
    )
    repeated_order_ids = {
        oid: count for oid, count in order_id_counts.items() if count > 1
    }

    exact_row_counts = Counter(tuple(sorted(row.items())) for row in rows)
    exact_duplicate_rows = sum(count - 1 for count in exact_row_counts.values() if count > 1)

    return {
        "source_file": path.as_posix(),
        "total_rows": len(rows),
        "columns": columns,
        "exact_duplicate_rows": exact_duplicate_rows,
        "repeated_order_ids": repeated_order_ids,
        "column_stats": column_stats,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Profile a legacy CSV export prior to ETL onboarding.",
    )
    parser.add_argument("csv_path", type=Path, help="Path to CSV export file.")
    parser.add_argument(
        "--samples",
        type=int,
        default=5,
        help="Max distinct non-empty sample values per column (default: 5).",
    )
    args = parser.parse_args(argv)
    print(json.dumps(profile_csv(args.csv_path, sample_limit=args.samples), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
