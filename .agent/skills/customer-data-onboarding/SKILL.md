---
name: customer-data-onboarding
description: >-
  Onboards a new enterprise customer's messy legacy CSV export into a strict
  ingestion API using profiling, deterministic normalization, dead-letter queue
  isolation, and an automated pytest verification loop. Use this skill when
  connecting a new client data export, triaging dead_letter_queue.json failures,
  or adapting the ETL pipeline for new schema or format quirks.
---

# Customer Data Onboarding (FDE Runbook)

Use this workflow to turn a one-off legacy customer CSV integration into a
repeatable, verified pipeline with zero silent data drops.

## Steps

1. **Profile the incoming export.**
   Run the zero-dependency profiler against the customer's CSV before writing
   mapping code:
   ```powershell
   python .agent/skills/customer-data-onboarding/scripts/profile_csv.py path/to/export.csv
   ```
   Review headers, row counts, blank/sentinel frequencies, duplicate IDs, and
   sample raw values for dates and monetary amounts.

2. **Confirm the target API contract.**
   Verify required fields, strict types (e.g. integer minor currency units,
   timezone-aware ISO-8601 UTC timestamps, nested line items), and idempotency
   semantics (`201 Created` vs. `409 Conflict`). Record customer-specific rules
   using [schema-mapping-checklist.md](./references/schema-mapping-checklist.md).

3. **Adapt normalization & deduplication rules.**
   Update or extend the adapter's pure normalizers (`adapter/normalizers.py`)
   rather than scattering ad-hoc parsing inside pipeline loops:
   - Treat sentinel placeholders (`NULL`, `N/A`, `none`, `-`, `TBD`) as missing.
   - Use `Decimal` with explicit rounding for currency → integer cents; never use `float`.
   - Normalize timestamps explicitly to UTC ISO-8601; quarantine ambiguous or
     impossible dates instead of guessing.
   - Deduplicate exact line items *before* aggregating nested order totals.
   - Quarantine financial mismatches (`stated total != sum(line items)`) rather
     than silently rewriting amounts; derive totals only when blank.

4. **Run the automated verification loop.**
   Execute the full test suite and adapter dry-run:
   ```powershell
   pytest -v
   python -m adapter --input path/to/export.csv --in-process --dlq dead_letter_queue.json --verbose
   ```
   Add targeted unit/E2E tests for every newly discovered customer quirk, and
   iterate until 100% of tests pass.

5. **Audit the dead-letter queue & sign off.**
   Confirm the row-accounting invariant holds:
   `accepted_rows + duplicate_rows + dlq_rows == total_input_rows`.
   Inspect `dead_letter_queue.json` grouped by `error_code`, confirm every
   quarantined row is genuinely unrecoverable (or needs a new rule), and hand
   the diagnostic summary back to the customer's data owner.
