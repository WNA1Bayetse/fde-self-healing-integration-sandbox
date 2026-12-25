"""Dead-letter queue (DLQ) writer and structured diagnostic records."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("adapter.dlq")


@dataclass(frozen=True)
class DLQEntry:
    """Single quarantined record with diagnostics for FDE triage."""

    row_number: int
    order_id: str | None
    stage: str
    error_code: str
    reason: str
    raw_row: dict[str, str]
    timestamp_utc: str


class DeadLetterQueue:
    """Collects unrecoverable rows and writes dead_letter_queue.json."""

    def __init__(self, source_file: str) -> None:
        self.source_file = source_file
        self.entries: list[DLQEntry] = []

    def add(
        self,
        *,
        row_number: int,
        order_id: str | None,
        stage: str,
        error_code: str,
        reason: str,
        raw_row: dict[str, str],
    ) -> DLQEntry:
        entry = DLQEntry(
            row_number=row_number,
            order_id=order_id,
            stage=stage,
            error_code=error_code,
            reason=reason,
            raw_row=dict(raw_row),
            timestamp_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self.entries.append(entry)
        logger.warning(
            "DLQ quarantine row=%d order_id=%s stage=%s code=%s reason=%s",
            entry.row_number,
            entry.order_id or "<missing>",
            entry.stage,
            entry.error_code,
            entry.reason,
        )
        return entry

    def error_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.entries:
            counts[entry.error_code] = counts.get(entry.error_code, 0) + 1
        return dict(sorted(counts.items()))

    def to_payload(self, summary: dict[str, Any]) -> dict[str, Any]:
        return {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source_file": self.source_file,
            "summary": summary,
            "records": [asdict(entry) for entry in self.entries],
        }

    def write(self, output_path: Path | str, summary: dict[str, Any]) -> Path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = self.to_payload(summary)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        logger.info("Wrote %d DLQ record(s) to %s", len(self.entries), target)
        return target
