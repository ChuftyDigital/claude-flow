# Implementation & Operations Guide

## What This Is

The Altuva Lead Intelligence Engine is a fully automated, auditable Python pipeline that discovers and scores people at target firms across two groups: structured credit professionals (Group A) and board/executive members (Group B). It ingests a structured firm list, fans out to authoritative public data sources — SEC EDGAR proxy filings, HKEX annual reports, KOSDAQ/DART disclosures, company websites, and DuckDuckGo search — extracts named persons with titles, scores them against Altuva's role taxonomy, deduplicates across sources, enforces a US-location gate for Group A, and writes clean, CRM-ready CSVs alongside a full data quality report. The engine is designed for weekly or monthly re-runs, produces an append-only raw audit log, and requires no paid API keys in safe mode.

---

## Prerequisites

- **Python 3.11+** (3.12 recommended)
- **Git** (to clone the repository)
- **pip** (bundled with Python)
- **Internet access** for public data sources in safe mode
- **Optional**: API keys for Proxycurl, PDL, or Apollo (api mode only)

---

## Installation

### Step 1 — Obtain the codebase

```bash
git clone https://github.com/altuva/lead-intelligence-engine.git
cd lead-intelligence-engine/altuva_leadgen
```

Or extract the delivered archive:

```bash
unzip altuva_lead_intelligence_engine.zip
cd altuva_leadgen
```

### Step 2 — Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate       # macOS / Linux
# .venv\Scripts\activate        # Windows PowerShell
```

### Step 3 — Install dependencies

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

This installs: requests, beautifulsoup4, lxml, pdfplumber, PyMuPDF, rapidfuzz, dnspython, pandas, aiohttp, pytest, pytest-cov.

### Step 4 — Configure environment (optional)

```bash
cp .env.example .env
# Open .env in your editor and adjust any settings.
# Safe mode works without any edits.
```

Key settings in `.env`:

| Variable | Default | Notes |
|----------|---------|-------|
| `PIPELINE_MODE` | `safe` | Use `api` to enable paid enrichment |
| `LOG_LEVEL` | `INFO` | Set to `DEBUG` for verbose output |
| `CACHE_DIR` | `data/cache` | Local cache for fetched pages |
| `OUTPUT_DIR` | `data/outputs` | All output files land here |
| `RATE_LIMIT_SEARCH` | `2.0` | Seconds between DuckDuckGo requests |
| `RATE_LIMIT_EDGAR` | `0.5` | Seconds between SEC EDGAR requests |
| `RATE_LIMIT_GENERAL` | `1.0` | Seconds between general web requests |

---

## Running the Pipeline

### Safe Mode (Recommended — No API Keys Required)

```bash
python -m src.cli run \
  --input data/input_firms.csv \
  --out data/outputs/people.csv \
  --mode safe
```

Safe mode uses only public, free sources: SEC EDGAR, HKEX, KOSDAQ/DART, company websites, DuckDuckGo. No credentials required. All network calls are rate-limited and cached locally.

### API Mode (Enhanced Enrichment)

```bash
python -m src.cli run \
  --input data/input_firms.csv \
  --out data/outputs/people.csv \
  --mode api
```

Requires `PROXYCURL_API_KEY`, `PDL_API_KEY`, or `APOLLO_API_KEY` set in `.env`. API mode adds LinkedIn profile resolution, verified email addresses, and phone numbers. Costs vary by provider — see provider pricing pages before enabling.

### Dry Run (Preview Without Network Calls)

```bash
python -m src.cli dry-run \
  --input data/input_firms.csv
```

Prints the full execution plan: which sources will be queried for each firm, estimated record counts based on previous runs, and mode settings. No network calls are made. Use this to confirm configuration before a real run.

### Validate Output

```bash
python -m src.cli validate \
  --input data/outputs/people.csv
```

Checks schema completeness, relevance score distribution, authority tier distribution, cross-validation rate, US gate compliance for Group A, and flags anomalies. Exits with code 1 if critical checks fail, 0 if all pass (with warnings allowed).

---

## All CLI Options

| Option | Flag | Default | Description |
|--------|------|---------|-------------|
| Input firms CSV | `--input` | `data/input_firms.csv` | Path to input firms file |
| Output people CSV | `--out` | `data/outputs/people.csv` | Primary output file path |
| Pipeline mode | `--mode` | `safe` | `safe` or `api` |
| Log level | `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| Cache directory | `--cache-dir` | `data/cache` | Where to store fetched page cache |
| Output directory | `--output-dir` | `data/outputs` | Directory for all output files |
| Force refresh | `--no-cache` | false | Bypass cache, re-fetch all sources |
| Firm filter | `--firm` | (all) | Run only for a single firm name |
| Max workers | `--workers` | `4` | Concurrent fetch workers |
| Score threshold | `--min-score` | `50` | Minimum relevance score for final output |
| Skip enrichment | `--skip-enrich` | false | Skip contact enrichment stage |
| Validate only | `--validate-only` | false | Run validation on existing output, no fetch |
| Quiet mode | `--quiet` | false | Suppress progress bars |
| Config file | `--config` | `.env` | Path to environment config file |

---

## Output Files

All files are written to `data/outputs/` (configurable via `--output-dir`).

| File | Description |
|------|-------------|
| `people.csv` | Primary output — all final persons, deduped and scored. One row per unique person-firm pair. |
| `people.jsonl` | JSONL version of `people.csv` for programmatic processing, one JSON object per line. |
| `people_core.csv` | Core identity columns only (person_id, firm, name, title, score) for lightweight sharing. |
| `people_sources.csv` | Normalized source evidence table — one row per person-source combination. |
| `people_contacts.csv` | Contact detail table — email, phone, LinkedIn per person. |
| `keywords.csv` | Keyword signal table — which keywords triggered for each person. |
| `firms.csv` | Firm-level metadata — domains, CIKs, target types, region. |
| `firm_coverage_analysis.csv` | Coverage metrics per firm — source counts, person counts, score distributions. |
| `source_matrix.csv` | Source-by-firm matrix showing which sources yielded results. |
| `data_quality_report.json` | QA metrics: authoritative ratio, cross-validation rate, US gate compliance, review queue size. |
| `run_summary.json` | Full run metadata: start time, duration, firm count, person count, mode, versions. |
| `review_queue.csv` | Records flagged for human review — low-confidence, ambiguous, or gate-failed records. |
| `raw_candidates.jsonl` | Append-only raw extraction log — every candidate before deduplication and scoring. |
| `raw_sources.csv` | All fetched URLs with HTTP status, source type, fetch time, cache hit/miss. |
| `run.log` | Detailed run log with timestamps, structured log records. |

---

## Common Issues & Fixes

### 1. Rate Limits / 429 Errors

**Symptom**: HTTP 429 responses from DuckDuckGo or EDGAR. Pipeline logs `RateLimitError` and retries.

**Fix**: Increase rate limit settings in `.env`:
```
RATE_LIMIT_SEARCH=5.0
RATE_LIMIT_GENERAL=3.0
```
The pipeline has built-in exponential backoff with jitter. If 429s persist, wait 10–15 minutes and re-run — cached results mean the pipeline resumes from where it left off.

### 2. PDF Parsing Failures

**Symptom**: `PDFParseError` or empty extraction from annual report PDFs. Usually affects HKEX filings with scanned pages.

**Fix**: The pipeline automatically falls back from `pdfplumber` to `PyMuPDF` for text extraction. For fully scanned PDFs (image-only), no text extraction is possible without OCR. Add the firm to `review_queue` manually. To add OCR support, install `pytesseract` and `Pillow` and set `PDF_OCR_FALLBACK=true` in `.env`.

### 3. Missing HKEX Annual Reports

**Symptom**: HKEX source returns no results for a Hong Kong firm.

**Fix**: Verify the SEHK stock code in `input_firms.csv`. HKEX codes are numeric (e.g., `234`, `193`). Check manually at `https://www.hkexnews.hk/` using the stock code. If the firm uses a non-standard filing format, add the direct annual report URL to `data/manual_sources.csv` and re-run.

### 4. SEC EDGAR CIK Not Found

**Symptom**: `EDGARCIKNotFoundError` for a NASDAQ-listed firm.

**Fix**: Verify the CIK in `input_firms.csv`. Look up the correct CIK at `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company=[firm_name]`. Update the `edgar_cik` column and re-run. If the firm recently changed its name, search by ticker symbol instead.

### 5. DuckDuckGo Blocking

**Symptom**: DuckDuckGo returns CAPTCHA pages or consistently empty results.

**Fix**: The pipeline detects CAPTCHA responses and skips to the next source. Increase `RATE_LIMIT_SEARCH` to `10.0` seconds. If blocking persists across sessions, the pipeline still runs against all other sources (EDGAR, HKEX, company sites). DuckDuckGo results are supplementary, not critical.

### 6. Empty Results for a Firm

**Symptom**: A firm produces zero candidates in `raw_candidates.jsonl`.

**Diagnosis steps**:
1. Check `raw_sources.csv` — which sources were attempted and what status codes were returned.
2. Check `run.log` for the firm — look for fetch errors or empty extractions.
3. Verify `firm_domain` in `input_firms.csv` is correct and the website is accessible.
4. Try `--firm "Firm Name" --log-level DEBUG` to isolate the firm.

**Fix**: Add the firm's correct website URL or annual report URL to `data/manual_sources.csv`. Re-run with `--no-cache --firm "Firm Name"`.

### 7. Unicode / Encoding Errors

**Symptom**: `UnicodeDecodeError` when parsing company websites or PDFs from Asian markets.

**Fix**: The pipeline uses UTF-8 with `errors='replace'` for all text ingestion. If a specific source consistently fails, add it to `data/source_exclusions.csv` with reason `encoding_unsupported`. For Korean (KOSDAQ) sources, ensure `DART_ENCODING=euc-kr` is set in `.env` if you observe garbled Korean characters.

### 8. Memory Usage with Large PDFs

**Symptom**: Pipeline uses excessive RAM when processing large annual report PDFs (>50MB).

**Fix**: The pipeline processes PDFs in streaming mode by default. If memory is still an issue:
- Set `PDF_MAX_PAGES=50` in `.env` to limit page processing per document.
- Set `PDF_CHUNK_SIZE=10` to process 10 pages at a time.
- For HKEX reports, the pipeline prioritises the "Directors and Senior Management" section and stops after it — this usually stays under 20 pages of actual extraction.

---

## Adding New Firms

To add a new firm to the pipeline:

1. **Open** `data/input_firms.csv` in a spreadsheet or text editor.

2. **Add a row** with the following columns:

   | Column | Required | Notes |
   |--------|----------|-------|
   | `firm_name` | Yes | Short display name |
   | `firm_normalized` | Yes | Full legal name — used as the join key in all outputs |
   | `target_type` | Yes | `structured_credit` or `board_exec` |
   | `ticker` | No | Exchange ticker symbol, if listed |
   | `exchange` | No | `NASDAQCM`, `SEHK`, `KOSDAQ`, etc. |
   | `edgar_cik` | No | SEC EDGAR CIK — required for NASDAQ/NYSE firms to get DEF 14A |
   | `firm_domain` | Yes | Primary website domain (e.g., `example.com`) — no `https://` |
   | `region` | Yes | `US`, `HK`, `KR`, `IL`, `GB`, etc. |

3. **Example row** for a new US structured credit firm:

   ```csv
   Blue Owl Capital,Blue Owl Capital Inc.,structured_credit,OWL,NYSE,0001823756,blueowl.com,US
   ```

4. **Re-run** the pipeline:

   ```bash
   python -m src.cli run --input data/input_firms.csv --out data/outputs/people.csv
   ```

5. **Check coverage** in `data/outputs/firm_coverage_analysis.csv` for the new firm row.

---

## Extending the Role Taxonomy

The role taxonomy lives in `/home/user/claude-flow/altuva_leadgen/src/extract/role_taxonomy.py`. It maps title patterns to role buckets and base scores.

### Structure

```python
ROLE_TAXONOMY = {
    "A_structured_credit": {
        "patterns": [
            r"structured credit",
            r"asset.?backed",
            r"abs\b",
            r"clo\b",
            ...
        ],
        "base_score": 25,
        "description": "Direct structured credit mandate"
    },
    ...
}
```

### To add a new role bucket

1. Open `src/extract/role_taxonomy.py`.
2. Add a new key to `ROLE_TAXONOMY` with `patterns`, `base_score`, and `description`.
3. Add the new bucket to `ROLE_BUCKET_PRIORITY` list (lower index = higher priority when a title matches multiple buckets).
4. Add keyword signals to `KEYWORD_SIGNALS` dict for the new bucket.
5. Re-run tests: `pytest tests/test_scoring.py -v`

### To add a new title pattern to an existing bucket

1. Open `src/extract/role_taxonomy.py`.
2. Find the appropriate role bucket.
3. Append your regex pattern to the `patterns` list. Patterns are case-insensitive.
4. Re-run: `pytest tests/test_scoring.py -v`

### Negative patterns (exclusions)

To exclude titles that would otherwise match (e.g., "HR Manager" in an `A_structured_credit` context):

```python
NEGATIVE_PATTERNS = [
    r"\bhr\b",
    r"human resources",
    r"recruiter",
    r"marketing",
    ...
]
```

Add patterns here to apply a `-30` penalty to any candidate whose title matches.

---

## CRM Integration (Clay / HubSpot Export)

The `people.csv` output is designed for direct import into Clay or HubSpot.

### Clay Column Mapping

| `people.csv` column | Clay field | Notes |
|--------------------|-----------|-------|
| `person_name` | `Name` | Full name |
| `email_inferred` | `Email` | Use only where `email_confidence >= 0.7` |
| `email_domain` | `Company Domain` | Always present |
| `linkedin_url` | `LinkedIn URL` | Present in api mode |
| `title_normalized` | `Title` | Cleaned title |
| `firm_normalized` | `Company` | Full legal firm name |
| `relevance_score` | `Lead Score` | 0–100 integer |
| `role_bucket` | `Segment` | e.g., `A_structured_credit` |
| `authority_tier` | `Source Tier` | `Tier 1`, `Tier 2`, `Tier 3` |
| `location_raw` | `Location` | Raw location string |
| `source_best` | `Lead Source` | Best source type |
| `retrieval_date` | `Date Added` | ISO 8601 |

**Clay import tip**: Filter to `relevance_score >= 70` and `qa_needs_review = False` before importing to keep your Clay table clean.

### HubSpot Column Mapping

| `people.csv` column | HubSpot property | Property type |
|--------------------|-----------------|---------------|
| `person_name` | `firstname` + `lastname` | Text (split on first space) |
| `email_inferred` | `email` | Email |
| `title_normalized` | `jobtitle` | Text |
| `firm_normalized` | `company` | Text |
| `firm_domain` (from firms.csv join) | `website` | URL |
| `relevance_score` | `lead_score` (custom) | Number |
| `role_bucket` | `hs_lead_status` or custom | Enum |
| `linkedin_url` | `linkedin_bio` | URL |
| `phone` | `phone` | Phone |
| `retrieval_date` | `createdate` | Date |

**HubSpot import tip**: Use HubSpot's "Import" wizard with the column mapping above. Set `email` as the deduplication key. For contacts without `email_inferred`, use `person_name` + `firm_normalized` as a composite identity.

### Recommended Pre-Import Filters

Before importing to any CRM, filter `people.csv` to:
- `relevance_score >= 70`
- `qa_needs_review = False`
- `qa_us_gate_failed = False` (for Group A)
- `authority_tier` in (`Tier 1`, `Tier 2`)

This typically yields the top 60–70% of records with highest confidence.
