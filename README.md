# fde-self-healing-integration-sandbox
# Self-Healing Customer Integration Sandbox (FDE Workflow)

A production-style **Forward Deployed Engineering (FDE)** reference project built with **Google Antigravity**. It simulates embedding with an enterprise customer to connect messy, inconsistent legacy data exports to a strict core ingestion API—complete with automated verification loops, dead-letter queuing, and a reusable platform skill.

## Key Features
* **Core Ingestion API (`/core_api`):** A strict FastAPI service enforcing ISO-8601 timestamps, integer currency amounts, and nested line-item schemas.
* **Self-Healing ETL Adapter (`/adapter`):** Cleans, normalizes, deduplicates, and syncs messy client CSV data while isolating unrecoverable rows into a `dead_letter_queue.json` with diagnostic logs.
* **Automated Verification Loop:** Includes a `pytest` suite that tests edge cases (mixed date formats, currency strings, null IDs, duplicates) and iterates until 100% of tests pass.
* **Productized FDE Skill (`SKILL.md`):** Abstracts the one-off customer integration pattern into a reusable `.agent/skills/` module for future client onboardings.

## Tech Stack
* **Agent Runtime:** Google Antigravity (Planning Mode, Verification Loops, `SKILL.md`)
* **Backend & Testing:** Python, FastAPI, Pytest
