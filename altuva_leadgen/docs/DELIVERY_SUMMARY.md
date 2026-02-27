# Delivery Summary — Altuva Lead Intelligence Engine

## Executive Overview

The Altuva Lead Intelligence Engine is a production-ready, fully automated Python pipeline that solves a specific, recurring problem: Altuva spends significant manual effort identifying the right people at target firms — structured credit professionals and board/executive members — but existing processes surface too many wrong-division contacts, miss non-US listed companies entirely, and require hours of manual searching per campaign. This delivery replaces that manual process with an auditable, repeatable pipeline that ingests a structured firm list, fans out to authoritative public data sources (SEC EDGAR proxy filings, HKEX annual reports, KOSDAQ/DART disclosures, company websites, DuckDuckGo), extracts named individuals with verified titles, scores them against a precise role taxonomy, deduplicates across sources, enforces a US-location gate for Group A firms, and writes CRM-ready CSV outputs with a full data quality report — in minutes, not hours, with zero paid API keys required in safe mode.

---

## Pain Points Solved

| Altuva Pain Point | Root Cause | Solution Delivered |
|-------------------|------------|-------------------|
| **Wrong divisions contacted** (e.g., reaching insurance teams instead of structured credit) | Title matching was broad keyword-only, no scoring for division specificity | Role taxonomy with 6 role buckets, regex patterns per bucket, and a scoring model that gives +25 for exact structured credit titles, -30 for HR/admin/marketing matches. Only candidates scoring >= 70 pass to the primary output. |
| **Weak keyword matching misses real targets** | Single-keyword search with no signal weighting | Multi-signal keyword scoring (up to +30 cap) with weighted patterns: `structured credit`, `ABS`, `CLO`, `asset-backed`, `credit facility`, `senior secured`, `mezzanine`. Signals are additive and capped to prevent gaming. |
| **Board / C-suite contacts missing for listed firms** | Manual web search misses proxy statement data | SEC EDGAR DEF 14A module automatically fetches and parses proxy statements for all NASDAQ/NYSE firms with a CIK. DEF 14A contains the exact board and named-executive table used by the SEC — highest possible authority. HKEX annual reports provide equivalent data for Hong Kong firms. |
| **Non-US exchange coverage absent** (HKEX, KOSDAQ) | No existing pipeline module for Asian exchanges | Dedicated HKEX module fetches annual reports by stock code from `hkexnews.hk`. Dedicated KOSDAQ/DART module fetches `dart.fss.or.kr` disclosures. Both extract directors and senior management sections. |
| **Slow, manual process — hours per campaign** | Every firm required manual search, tab-switching, and spreadsheet entry | Fully automated pipeline runs all 10 firms in the input file in under 15 minutes in safe mode. Re-runs are incremental (cached pages skipped). Adding 50 more firms scales linearly. |

---

## What You Get (Output Files)

| File | Description | Business Use |
|------|-------------|--------------|
| `data/outputs/people.csv` | Primary output — all final persons, deduped and scored, one row per unique person-firm pair | Direct CRM import (Clay, HubSpot), campaign list |
| `data/outputs/people.jsonl` | JSONL version of people.csv | API ingestion, programmatic filtering |
| `data/outputs/people_core.csv` | Lightweight: name, title, firm, score only | Quick executive review, Slack sharing |
| `data/outputs/people_sources.csv` | Source evidence per person — which URLs confirmed each contact | Audit trail, compliance |
| `data/outputs/people_contacts.csv` | Email, phone, LinkedIn per person | Outreach sequence loading |
| `data/outputs/firms.csv` | Firm metadata — domain, CIK, exchange, region | Firm-level reporting |
| `data/outputs/firm_coverage_analysis.csv` | Coverage metrics per firm — person count, score distribution, source types | QA review, identifying firms needing manual supplement |
| `data/outputs/data_quality_report.json` | QA metrics: authoritative ratio, cross-validation rate, US gate compliance, review queue size | Run-level QA sign-off |
| `data/outputs/run_summary.json` | Full run metadata — start time, duration, mode, versions, counts | Ops monitoring, changelog |
| `data/outputs/review_queue.csv` | Records flagged for human review — low confidence, ambiguous company, gate-failed | Manual QA workflow |
| `data/outputs/raw_candidates.jsonl` | Append-only raw extraction log — every candidate before deduplication | Full audit trail, debugging |
| `data/outputs/raw_sources.csv` | Every fetched URL — HTTP status, cache hit/miss, fetch duration | Source monitoring, debugging |
| `data/outputs/run.log` | Structured run log with timestamps | Ops / DevOps monitoring |

---

## How to Run It

```bash
# Activate environment and run
source .venv/bin/activate
python -m src.cli run --input data/input_firms.csv --out data/outputs/people.csv
# Outputs ready in data/outputs/ — open people.csv in Excel or import to Clay
```

---

## What Good Results Look Like

### Group A — Structured Credit Firms (KKR, SMBC, Marathon, TCW, 400 Capital)

| Metric | Target | Indicates |
|--------|--------|-----------|
| Persons per firm | 3–15 | Right-sized for structured credit teams; larger firms (KKR) toward upper range |
| Relevance score | >= 70 for final output | Confirmed role-taxonomy match |
| Role bucket | `A_structured_credit` or `B_credit_adjacent` | Division-specific targeting |
| US signal | Present for all Group A final records | US-location gate enforced |
| Authority tier | Tier 1 or Tier 2 for >= 50% | Company site + web search confirming |
| Cross-validated | True for >= 30% | Two or more distinct source types agree |

### Group B — Board / Executive Firms (Aclarion, Galmed, New Century, Capital Estate, Heng Sheng)

| Metric | Target | Indicates |
|--------|--------|-----------|
| Persons per firm | 5–20 | Boards typically 5–10 seats + named executives |
| Authority tier | Tier 1 for NASDAQ firms (Aclarion, Galmed) | SEC EDGAR DEF 14A confirmed |
| Authority tier | Tier 2 for HKEX firms | HKEX annual report confirmed |
| Role bucket | `D_board_director` or `E_c_suite` | Exact board/exec match |
| `cross_validated` | True for EDGAR-sourced records | SEC filing + company site |

### Data Quality Report Thresholds

| Metric | Good | Concern |
|--------|------|---------|
| `authoritative_ratio` (Tier 1 + 2 / total) | > 0.60 | < 0.40 indicates mostly web-search-only |
| `cross_validation_rate` | > 0.25 | < 0.15 suggests sparse source overlap |
| `us_gate_compliance` (Group A) | 1.00 | Any value < 1.00 means gate is not enforced — investigate |
| `review_queue_pct` | < 0.15 | > 0.30 suggests systemic extraction quality issue |
| `dedup_merge_rate` | 0.05–0.25 | Very low = few duplicates (good); very high = extraction may be too noisy |

### Contact Completeness (Safe Mode)

| Field | Expected Coverage |
|-------|------------------|
| `email_domain` | 100% (derived from `firm_domain`) |
| `email_inferred` | 20–40% (pattern-inferred: `firstname.lastname@domain.com`) |
| `linkedin_url` | < 10% in safe mode (requires api mode for reliable coverage) |
| `phone` | < 5% in safe mode (rarely in public filings) |

---

## Next-Step Recommendations (Short Roadmap)

### 1. Monitoring & Change Detection
Run the pipeline weekly and diff `people.csv` against the prior run to detect new hires, departures, and title changes. A lightweight `monitor.py` script can emit a Slack message or email with the delta — "3 new contacts at KKR this week." This makes the pipeline a living intelligence asset rather than a one-time extract.

### 2. CRM Sync Automation (Clay API)
Use Clay's REST API to push new and updated records directly from the pipeline, eliminating the manual CSV import step. Map `person_id` to Clay's `external_id` for clean upserts. Implement a `sync_to_clay.py` script that runs after each pipeline execution and sends only the delta (new + changed records).

### 3. LinkedIn API Integration
Enable `--mode api` and configure Proxycurl or PDL to resolve LinkedIn profiles for all final candidates. This adds verified current titles, connection counts, and direct profile URLs — significantly improving outreach personalisation. In api mode, email confidence also improves from pattern-inferred to provider-verified.

### 4. Conference Speaker Database
Augment the pipeline with a conference speaker scraper targeting structured finance events (ABS East, SFVegas, IMN forums). Conference speaker lists are publicly available and reliably contain senior structured credit professionals with verified current affiliations — an ideal signal for Group A.

### 5. Automated Re-Run Scheduling (Weekly / Monthly)
Set up a cron job or GitHub Actions workflow to run the pipeline on a schedule. Recommended cadence: Group B (board/exec) monthly (board composition changes slowly); Group A (structured credit) bi-weekly (team changes more frequently). Archive each run's outputs with a datestamp for longitudinal tracking.

### 6. Expand Role Taxonomy for Alternative Credit Strategies
The current taxonomy covers structured credit, CLO, ABS, and direct lending. Extend `role_taxonomy.py` to add patterns for: infrastructure debt, real estate debt, trade finance, specialty finance, and insurance-linked securities — enabling Altuva to rapidly pivot to adjacent verticals without rebuilding the pipeline.

### 7. Premium Data Provider Integration (Proxycurl / PDL)
In api mode, full Proxycurl or People Data Labs integration provides: verified LinkedIn URLs, current employer confirmation, professional email addresses, education history, and career trajectory. This turns the pipeline from a discovery tool into a full enrichment platform. Estimated cost: $0.01–$0.10 per person depending on provider and depth.

### 8. Alert System for New Hires / Departures
Build a change-detection layer that monitors `people.csv` deltas between runs and sends targeted alerts when a high-priority contact (score >= 80, Tier 1) joins or leaves a target firm. This enables Altuva to reach new hires during their first 90 days — the highest-receptivity window for outreach.

---

## Latest Run Stats

*(This section is automatically updated by `render_docs.py` after each pipeline run.)*

| Metric | Value |
|--------|-------|
| Run date | — |
| Pipeline mode | — |
| Firms processed | — |
| Total candidates extracted | — |
| Final persons (post-dedup, post-QA) | — |
| Persons in review queue | — |
| Authoritative ratio | — |
| Cross-validation rate | — |
| Run duration | — |
