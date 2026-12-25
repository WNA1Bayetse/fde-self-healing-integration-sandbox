# Customer Schema Mapping Checklist

Copy this checklist per enterprise onboarding to document source quirks and sign-off decisions.

## Source Export Metadata
- **Customer / Source System:** `<name>`
- **Sample Export File:** `<path>`
- **CSV Grain:** `flat multi-row (1 row = 1 line item)` | `1 row = 1 order`
- **Primary Order Key:** `<column>`
- **Deduplication Key:** `<(order_id, sku, qty, unit_price_cents)>`
- **Default Currency / Locale:** `<USD / US MM/DD/YYYY | EUR / DD/MM/YYYY>`

## Field Mapping Table

| Target API Field | Source Column | Normalization Rule | Null / Invalid Policy |
| :--- | :--- | :--- | :--- |
| `order_id` | `order_id` | Strip whitespace; reject sentinels | Quarantine (`MISSING_ID`) |
| `customer_id` | `customer_id` | Strip whitespace; reject sentinels | Quarantine (`MISSING_ID`) |
| `occurred_at` | `order_date` | Parse explicit formats → UTC ISO-8601 | Quarantine (`INVALID_TIMESTAMP`) |
| `currency` | `currency` | Uppercase ISO-4217; infer from symbol/code if blank | Quarantine on conflict (`CURRENCY_MISMATCH`) |
| `total_amount_cents` | `total_amount` | `Decimal` → integer cents; derive only when blank | Quarantine mismatch (`TOTAL_MISMATCH`) |
| `line_items[].sku` | `sku` | Strip whitespace; reject sentinels | Quarantine (`MISSING_ID`) |
| `line_items[].description` | `item_name` | Strip whitespace; reject sentinels | Quarantine (`MISSING_FIELD`) |
| `line_items[].quantity` | `qty` | Strict positive integer | Quarantine (`INVALID_QUANTITY`) |
| `line_items[].unit_price_cents` | `unit_price` | `Decimal` → non-negative integer cents | Quarantine (`INVALID_AMOUNT` / `NEGATIVE_AMOUNT`) |

## Verification Sign-Off
- [ ] `profile_csv.py` run on representative production-like sample.
- [ ] Every newly discovered date/currency/sentinel quirk covered by `pytest`.
- [ ] Row-accounting invariant verified (`accepted + duplicates + dlq == total`).
- [ ] Idempotent re-run verified (`409 Conflict` handled as already ingested).
- [ ] `dead_letter_queue.json` error codes reviewed with customer data owner.
