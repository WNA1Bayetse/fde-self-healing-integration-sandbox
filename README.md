# Self-Healing Customer Integration Sandbox (FDE Workflow)

A production-style **Forward Deployed Engineering (FDE)** reference project built with **Google Antigravity**. It simulates embedding with an enterprise customer to connect messy, inconsistent legacy ERP CSV exports to a strict core ingestion API—complete with automated verification loops, dead-letter queuing, and a reusable platform skill.

## Key Features
* **Core Ingestion API (`core_api/`):** A strict FastAPI service enforcing timezone-aware ISO-8601 UTC timestamps, strict integer minor-unit currency amounts (`*_cents`), uppercase ISO-4217 currency codes, nested `line_items` schemas, and exact line-item total matching (`409 Conflict` on duplicate `order_id`).
* **Self-Healing ETL Adapter (`adapter/`):** Normalizes mixed date formats, US/European currency strings (via `Decimal`, never `float`), and sentinel nulls; deduplicates exact line items before grouping flat ERP rows by `order_id`; derives blank totals; quarantines mismatched/unrecoverable rows into `dead_letter_queue.json` with diagnostic logs; and enforces a zero-silent-drop row-accounting invariant.
* **Automated Verification Loop (`tests/`):** A 61-test `pytest` suite covering strict API contract enforcement, normalizer edge cases, end-to-end fixture ingestion, DLQ structure, conflicting order headers, and idempotent re-runs.
* **Productized FDE Skill (`.agent/skills/customer-data-onboarding/`):** Packages the onboarding runbook (`SKILL.md`), mapping checklist (`references/schema-mapping-checklist.md`), and a zero-dependency CSV profiler (`scripts/profile_csv.py`) for future client onboardings.

## Project Structure

```text
├── .agent/skills/customer-data-onboarding/
│   ├── SKILL.md
│   ├── references/schema-mapping-checklist.md
│   └── scripts/profile_csv.py
├── adapter/
│   ├── __main__.py        # CLI runner (live HTTP or --in-process)
│   ├── dlq.py             # Dead-letter queue writer & diagnostics
│   ├── normalizers.py     # Pure timestamp, currency, and ID normalizers
│   └── pipeline.py        # Extract -> normalize -> deduplicate -> sync
├── core_api/
│   ├── main.py            # FastAPI routes (/health, /v1/orders)
│   ├── schemas.py         # Strict Pydantic v2 models
│   └── store.py           # Thread-safe in-memory order store
├── data/
│   └── legacy_orders.csv  # Messy multi-row ERP export fixture (19 rows)
├── examples/
│   └── sample_dead_letter_queue.json
└── tests/
    ├── test_adapter_e2e.py
    ├── test_core_api.py
    └── test_normalizers.py
```

## Quickstart

### 1. Environment Setup (Optional Virtualenv)
Python 3.11+ is required:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Run the Automated Verification Suite

```powershell
pytest -v
```

### 3. Run the ETL Adapter (In-Process Demo)

Runs against an in-process FastAPI `TestClient` with no separate server needed:

```powershell
python -m adapter --input data/legacy_orders.csv --in-process --dlq dead_letter_queue.json --verbose
```

Runtime `dead_letter_queue.json` is gitignored; inspect a committed sample run in [examples/sample_dead_letter_queue.json](examples/sample_dead_letter_queue.json).

### 4. Run Against a Live Core Ingestion API Server

Terminal 1:
```powershell
uvicorn core_api.main:app --reload
```

Terminal 2:
```powershell
python -m adapter --input data/legacy_orders.csv --api-url http://127.0.0.1:8000 --dlq dead_letter_queue.json --verbose
```

### 5. Profile a New Customer CSV (FDE Skill Helper)

```powershell
python .agent/skills/customer-data-onboarding/scripts/profile_csv.py data/legacy_orders.csv
```

## Row-Accounting & DLQ Policy

Every run enforces:

```text
accepted_rows + duplicate_rows + dlq_rows == total_input_rows
```

On `data/legacy_orders.csv` (19 data rows):
- **5 orders ingested** (`6` accepted rows, including multi-row `ORD-1001` and derived-total `ORD-1003`)
- **2 exact duplicate rows skipped** (`ORD-1001` row 4, `ORD-1005` row 20)
- **11 rows quarantined** to DLQ (`MISSING_ID: 3`, `INVALID_TIMESTAMP: 2`, `NEGATIVE_AMOUNT: 2`, `TOTAL_MISMATCH: 2`, `INVALID_AMOUNT: 1`, `INVALID_QUANTITY: 1`)

Orders with a blank `total_amount` derive their total from `sum(quantity * unit_price_cents)`. Orders whose stated `total_amount` disagrees with the line-item sum are quarantined (`TOTAL_MISMATCH`) rather than silently rewritten.

## Tech Stack
* **Agent Runtime:** Google Antigravity (Planning Mode, Verification Loops, `SKILL.md`)
* **Backend & Testing:** Python, FastAPI, Pydantic v2, HTTPX, Pytest
