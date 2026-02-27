# Altuva Lead Intelligence Engine

> Automated, auditable lead intelligence pipeline for structured credit and board/executive discovery.

## Quickstart

```bash
# 1. Clone and set up environment
cd altuva_leadgen
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure (optional — defaults work in safe mode)
cp .env.example .env

# 3. Run pipeline (safe mode — no API keys needed)
python -m src.cli run --input data/input_firms.csv --out data/outputs/people.csv

# 4. Validate outputs
python -m src.cli validate --input data/outputs/people.csv
```

## Example Output (first 5 rows, people.csv)

```
person_id,firm_normalized,person_name,title_normalized,role_bucket,relevance_score,authority_tier,...
abc123,KKR & Co. Inc.,John Smith,Head of Asset Backed Finance,A_structured_credit,88,Tier 2,...
def456,KKR & Co. Inc.,Jane Doe,Managing Director - Structured Credit,A_structured_credit,85,Tier 2,...
...
```

## Modes

| Mode | Command | Notes |
|------|---------|-------|
| Safe | `--mode safe` | No paid APIs. Uses SEC EDGAR, HKEX, KOSDAQ public docs, DuckDuckGo, company sites. |
| API | `--mode api` | Requires API keys for Proxycurl/PDL/Apollo. Set in .env. |

## Output Files

| File | Description |
|------|-------------|
| `data/outputs/people.csv` | Primary output — all final persons, deduped and scored |
| `data/outputs/people.jsonl` | JSONL version for programmatic processing |
| `data/outputs/firms.csv` | Firm-level metadata |
| `data/outputs/firm_coverage_analysis.csv` | Coverage metrics per firm |
| `data/outputs/data_quality_report.json` | QA metrics and counts |
| `data/outputs/run_summary.json` | Full run metadata |
| `data/outputs/review_queue.csv` | Records needing human review |
| `data/outputs/raw_candidates.jsonl` | Complete raw extraction log |
| `data/outputs/raw_sources.csv` | All fetched sources with status |
| `data/outputs/run.log` | Detailed run log |

## Environment Variables

See `.env.example` for all options. Key variables:
- `PIPELINE_MODE` — `safe` or `api`
- `LOG_LEVEL` — `DEBUG`, `INFO`, `WARNING`, `ERROR`
- `CACHE_DIR` — local cache directory (default: `data/cache`)

## CLI Reference

```
python -m src.cli run        # Run full pipeline
python -m src.cli dry-run    # Preview plan without network calls
python -m src.cli validate   # Validate output CSV schema + data quality
```
