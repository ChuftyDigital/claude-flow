#!/usr/bin/env python3
"""
Altuva Lead Intelligence Engine — CLI

Usage:
  python -m src.cli run --input data/input_firms.csv --out data/outputs/people.csv
  python -m src.cli dry-run --input data/input_firms.csv
  python -m src.cli validate --input data/outputs/people.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Minimum columns required in input CSV
INPUT_REQUIRED_COLUMNS = {"firm_name", "target_type"}

# All columns that must appear in people.csv output
PEOPLE_CSV_REQUIRED_COLUMNS = [
    "person_id",
    "firm_id",
    "firm_normalized",
    "target_type",
    "person_name",
    "person_name_original",
    "title_normalized",
    "title_original",
    "title_alt",
    "role_bucket",
    "relevance_score",
    "authority_tier",
    "qa_us_gate_failed",
    "qa_ambiguous_company",
    "qa_needs_review",
    "cross_validated",
    "score_breakdown_title",
    "score_breakdown_keyword",
    "score_breakdown_authority",
    "score_breakdown_location",
    "score_breakdown_cross_validation",
    "source_best",
    "source_urls",
    "source_types",
    "extracted_text_span",
    "bio_snippet",
    "email_inferred",
    "email_confidence",
    "email_method",
    "email_domain",
    "email_source",
    "linkedin_url",
    "phone",
    "location_raw",
    "us_signal",
    "merged_from",
    "retrieval_date",
    "content_hash",
]

VALID_AUTHORITY_TIERS = {"1", "2", "3", "4", ""}
VALID_TARGET_TYPES = {"structured_credit", "board_exec"}

# Sources that would be used in dry-run plan display
SOURCE_PLAN = {
    "structured_credit": ["web_search", "company_site"],
    "board_exec_nasdaq": ["sec_edgar", "company_site", "web_search"],
    "board_exec_sehk": ["hkex_public", "company_site", "web_search", "pdf_annual_report"],
    "board_exec_kosdaq": ["dart_fss", "company_site", "web_search", "pdf_annual_report"],
    "board_exec_other": ["company_site", "web_search"],
}


# ---------------------------------------------------------------------------
# Input reading
# ---------------------------------------------------------------------------


def _read_input_csv(path: str) -> list[dict]:
    """
    Read input firms CSV. Returns list of dicts.
    Raises SystemExit with an error message if the file cannot be read
    or is missing required columns.
    """
    if not os.path.exists(path):
        _die(f"Input file not found: {path}")
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            rows = list(reader)
            if not rows:
                _die(f"Input file is empty: {path}")
            headers = set(reader.fieldnames or [])
            missing = INPUT_REQUIRED_COLUMNS - headers
            if missing:
                _die(
                    f"Input CSV is missing required columns: {sorted(missing)}\n"
                    f"Found columns: {sorted(headers)}"
                )
            return rows
    except Exception as exc:
        _die(f"Failed to read input CSV: {exc}")
    return []  # unreachable, satisfies type checker


def _read_output_csv(path: str) -> tuple[list[str], list[dict]]:
    """
    Read an existing output people.csv.
    Returns (fieldnames, rows).
    """
    if not os.path.exists(path):
        _die(f"Output file not found: {path}")
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            rows = list(reader)
            fieldnames: list[str] = list(reader.fieldnames or [])
            return fieldnames, rows
    except Exception as exc:
        _die(f"Failed to read output CSV: {exc}")
    return [], []  # unreachable


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _die(message: str) -> None:
    """Print an error message to stderr and exit with code 1."""
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(1)


def _bool_arg(value: str) -> bool:
    """Convert 'true'/'false' string argument to bool."""
    v = value.strip().lower()
    if v in ("true", "1", "yes"):
        return True
    if v in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(
        f"Expected true/false, got: {value!r}"
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sources_for_dry_run(firm: dict) -> list[str]:
    """Return the list of sources for a firm in the dry-run plan."""
    target_type = (firm.get("target_type") or "").strip().lower()
    exchange = (firm.get("exchange") or "").upper()

    if target_type == "structured_credit":
        return SOURCE_PLAN["structured_credit"]

    if exchange in ("NASDAQ", "NASDAQCM", "NASDAQGS", "NASDAQGM"):
        return SOURCE_PLAN["board_exec_nasdaq"]
    if exchange in ("SEHK", "HKEX", "HKEx"):
        return SOURCE_PLAN["board_exec_sehk"]
    if exchange in ("KOSDAQ", "KRX", "KSE"):
        return SOURCE_PLAN["board_exec_kosdaq"]
    return SOURCE_PLAN["board_exec_other"]


def _queries_for_dry_run(firm: dict, sources: list[str]) -> list[str]:
    """Generate human-readable query descriptions for each source."""
    firm_name = firm.get("firm_name") or firm.get("firm_normalized") or "(unknown)"
    domain = firm.get("firm_domain") or ""
    edgar_cik = firm.get("edgar_cik") or ""
    ticker = firm.get("ticker") or ""
    queries = []
    for source in sources:
        if source == "web_search":
            q = f'DuckDuckGo: "{firm_name}" board directors executives leadership'
            if domain:
                q += f" site:{domain}"
            queries.append(q)
        elif source == "company_site":
            base = firm.get("base_url") or f"https://www.{domain}" if domain else f"https://{firm_name.lower().replace(' ', '')}.com"
            queries.append(
                f"Company site: {base}/about/team, /leadership, /board, /management"
            )
        elif source == "sec_edgar":
            cik_display = edgar_cik or "(CIK unknown)"
            queries.append(
                f"SEC EDGAR: DEF 14A (proxy) for CIK {cik_display}, fallback 10-K"
            )
        elif source == "hkex_public":
            code_display = ticker or "(stock code unknown)"
            queries.append(
                f"HKEX News: Annual report filings for stock code {code_display}"
            )
        elif source == "dart_fss":
            queries.append(
                f"DART/FSS: Disclosure filings for \"{firm_name}\""
            )
        elif source == "pdf_annual_report":
            queries.append(
                f"PDF Annual Report: Download and extract board/management pages"
            )
        else:
            queries.append(f"Source: {source}")
    return queries


def _print_completion_summary(run_summary: dict) -> None:
    """Print a completion summary table to stdout."""
    print()
    print("=" * 64)
    print(f"  RUN COMPLETE  {_now_iso()}")
    print("=" * 64)
    print(f"  run_id           : {run_summary.get('run_id', 'N/A')}")
    print(f"  mode             : {run_summary.get('mode', 'N/A')}")
    print(f"  firms_processed  : {run_summary.get('firms_processed', 0)}")
    print(f"  firms w/ results : {run_summary.get('firms_with_results', 0)}")
    print(f"  raw_candidates   : {run_summary.get('total_candidates_raw', 0)}")
    print(f"  final_candidates : {run_summary.get('total_candidates_final', 0)}")
    print(f"  sources_fetched  : {run_summary.get('sources_fetched', 0)}")
    print(f"  sources_failed   : {run_summary.get('sources_failed', 0)}")
    print(f"  emails_inferred  : {run_summary.get('emails_inferred', 0)}")
    print(f"  enrichment_hits  : {run_summary.get('enrichment_hits', 0)}")
    print(f"  review_queue     : {run_summary.get('review_queue_count', 0)}")
    print(f"  elapsed          : {run_summary.get('elapsed_seconds', 0):.1f}s")

    qa = run_summary.get("qa_summary", {})
    if qa:
        print()
        print("  QA Removals:")
        print(f"    us_gate_failed    : {qa.get('us_gate_failed', 0)}")
        print(f"    ambiguous_company : {qa.get('ambiguous_company', 0)}")
        print(f"    duplicates_removed: {qa.get('duplicates_removed', 0)}")
        print(f"    low_score_removed : {qa.get('low_score_removed', 0)}")

    per_firm = run_summary.get("per_firm", {})
    if per_firm:
        print()
        print("  Per-Firm Results:")
        print(f"  {'Firm':<36} {'Raw':>5} {'Final':>6} {'Srcs':>5}")
        print("  " + "-" * 56)
        for firm_id, stats in sorted(per_firm.items()):
            name = stats.get("firm_normalized", firm_id)[:35]
            final = stats.get("candidates_final", 0)
            raw = stats.get("candidates_raw", 0)
            srcs = stats.get("sources_fetched", 0)
            print(f"  {name:<36} {raw:>5} {final:>6} {srcs:>5}")

    print("=" * 64)
    print()


def _print_lina_summary(run_summary: dict, output_dir: str) -> None:
    """Print a 'What to send Lina' section after a successful run."""
    final_count = run_summary.get("total_candidates_final", 0)
    people_csv = os.path.join(output_dir, "people.csv")
    run_id = run_summary.get("run_id", "N/A")
    elapsed = run_summary.get("elapsed_seconds", 0)

    print()
    print("=" * 64)
    print("  WHAT TO SEND LINA")
    print("=" * 64)
    print(f"  Run ID    : {run_id}")
    print(f"  Generated : {_now_iso()}")
    print(f"  Elapsed   : {elapsed:.1f}s")
    print()
    print(f"  Primary deliverable:")
    print(f"    {people_csv}")
    print(f"    {final_count} qualified contacts")
    print()

    per_firm = run_summary.get("per_firm", {})
    if per_firm:
        print("  Coverage breakdown:")
        for firm_id, stats in sorted(per_firm.items()):
            name = stats.get("firm_normalized", firm_id)
            final = stats.get("candidates_final", 0)
            print(f"    {name:<40} {final:>4} contacts")

    review_count = run_summary.get("review_queue_count", 0)
    if review_count:
        review_path = os.path.join(output_dir, "review_queue.csv")
        print()
        print(f"  Review queue ({review_count} flagged — US-gate failed or ambiguous):")
        print(f"    {review_path}")

    qa = run_summary.get("qa_summary", {})
    us_gate = qa.get("us_gate_failed", 0)
    if us_gate:
        print()
        print(f"  Note: {us_gate} candidates were US-gate filtered from structured credit firms.")
        print(f"        Re-run with --include-gated true to include them.")

    print()
    print("  Supporting files:")
    for fname in (
        "run_summary.json",
        "data_quality_report.json",
        "firm_coverage_analysis.csv",
        "source_matrix.csv",
        "people_core.csv",
        "people_sources.csv",
        "people_contacts.csv",
        "keywords.csv",
        "raw_sources.csv",
        "run.log",
    ):
        fpath = os.path.join(output_dir, fname)
        if os.path.exists(fpath):
            size = os.path.getsize(fpath)
            print(f"    {fname:<40} ({size:,} bytes)")
    print("=" * 64)
    print()


# ---------------------------------------------------------------------------
# Subcommand: run
# ---------------------------------------------------------------------------


def cmd_run(args: argparse.Namespace) -> int:
    """Execute the full pipeline."""
    from src.pipeline import LeadIntelligencePipeline

    input_path: str = args.input
    out_path: str = args.out
    mode: str = args.mode
    max_per_firm: int = args.max_per_firm
    min_score: int = args.min_score
    use_cache: bool = args.cache
    do_enrich: bool = args.enrich if args.enrich is not None else (mode == "api")
    emit_normalized: bool = args.emit_normalized
    include_gated: bool = args.include_gated
    do_review_queue: bool = args.review_queue
    verbose_report: bool = args.verbose_report

    # Derive output directory from --out path
    output_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(output_dir, exist_ok=True)

    # Read input
    input_firms = _read_input_csv(input_path)
    print(f"[altuva] Loaded {len(input_firms)} firms from {input_path}")
    print(f"[altuva] Mode: {mode}  Cache: {use_cache}  Enrich: {do_enrich}")
    print(f"[altuva] Output dir: {output_dir}")
    print()

    # Build config
    config: dict[str, Any] = {
        "mode": mode,
        "output_dir": output_dir,
        "max_per_firm": max_per_firm,
        "min_score": min_score,
        "cache": use_cache,
        "enrich": do_enrich,
    }

    options: dict[str, Any] = {
        "max_per_firm": max_per_firm,
        "min_score": min_score,
        "emit_normalized": emit_normalized,
        "include_gated": include_gated,
        "review_queue": do_review_queue,
        "verbose_report": verbose_report,
        "enrich": do_enrich,
    }

    # Instantiate and run pipeline
    pipeline = LeadIntelligencePipeline(
        config=config,
        mode=mode,
        cache=use_cache,
        verbose=True,
    )

    try:
        run_summary = pipeline.run(
            input_firms=input_firms,
            output_dir=output_dir,
            options=options,
        )
    except KeyboardInterrupt:
        print("\n[altuva] Pipeline interrupted by user.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"\n[altuva] Pipeline failed: {exc}", file=sys.stderr)
        raise

    # Print completion summary
    _print_completion_summary(run_summary)

    if verbose_report:
        _print_lina_summary(run_summary, output_dir)

    return 0


# ---------------------------------------------------------------------------
# Subcommand: dry-run
# ---------------------------------------------------------------------------


def cmd_dry_run(args: argparse.Namespace) -> int:
    """Print a dry-run plan without making any network requests."""
    input_path: str = args.input

    input_firms = _read_input_csv(input_path)

    print()
    print("=" * 68)
    print(f"  DRY-RUN PLAN  —  {len(input_firms)} firms  —  {_now_iso()}")
    print("=" * 68)
    print(f"  Input : {input_path}")
    print(f"  Note  : No network requests will be made.")
    print()

    for i, firm in enumerate(input_firms, 1):
        firm_name = firm.get("firm_name") or firm.get("firm_normalized") or "(unknown)"
        target_type = (firm.get("target_type") or "").strip().lower()
        exchange = (firm.get("exchange") or "").upper()
        domain = firm.get("firm_domain") or firm.get("domain") or ""
        ticker = firm.get("ticker") or ""
        edgar_cik = firm.get("edgar_cik") or ""
        region = firm.get("region") or ""

        sources = _sources_for_dry_run(firm)
        queries = _queries_for_dry_run(firm, sources)

        # US gate note
        us_gate_note = ""
        if target_type == "structured_credit":
            us_gate_note = "  [US gate ACTIVE — non-US signals will be filtered]"

        print(f"  [{i:02d}] {firm_name}")
        print(f"       target_type : {target_type or '(not set)'}")
        if exchange:
            print(f"       exchange    : {exchange}")
        if ticker:
            print(f"       ticker      : {ticker}")
        if edgar_cik:
            print(f"       edgar_cik   : {edgar_cik}")
        if domain:
            print(f"       domain      : {domain}")
        if region:
            print(f"       region      : {region}")
        if us_gate_note:
            print(us_gate_note)
        print(f"       sources ({len(sources)}) : {', '.join(sources)}")
        print(f"       queries:")
        for q in queries:
            print(f"         - {q}")
        print()

    print("=" * 68)
    print(f"  Total sources to fetch: {sum(len(_sources_for_dry_run(f)) for f in input_firms)}")
    print("=" * 68)
    print()

    return 0


# ---------------------------------------------------------------------------
# Subcommand: validate
# ---------------------------------------------------------------------------


def cmd_validate(args: argparse.Namespace) -> int:
    """Validate an existing people.csv output file."""
    input_path: str = args.input

    fieldnames, rows = _read_output_csv(input_path)

    print()
    print("=" * 64)
    print(f"  VALIDATE: {input_path}")
    print(f"  Rows: {len(rows)}")
    print("=" * 64)

    issues: list[str] = []
    pass_count = 0
    fail_count = 0

    # Check 1: required columns present
    present_cols = set(fieldnames)
    missing_cols = [c for c in PEOPLE_CSV_REQUIRED_COLUMNS if c not in present_cols]
    if missing_cols:
        issues.append(
            f"MISSING COLUMNS ({len(missing_cols)}): {', '.join(missing_cols)}"
        )
        fail_count += 1
    else:
        print(f"  [PASS] All {len(PEOPLE_CSV_REQUIRED_COLUMNS)} required columns present")
        pass_count += 1

    # Check 2: no empty person_id
    empty_person_ids = [
        i + 1
        for i, row in enumerate(rows)
        if not (row.get("person_id") or "").strip()
    ]
    if empty_person_ids:
        sample = empty_person_ids[:5]
        issues.append(
            f"EMPTY person_id on {len(empty_person_ids)} rows (first rows: {sample})"
        )
        fail_count += 1
    else:
        print(f"  [PASS] person_id is non-empty on all {len(rows)} rows")
        pass_count += 1

    # Check 3: relevance_score in range 0–100
    invalid_scores: list[tuple[int, str]] = []
    for i, row in enumerate(rows):
        score_raw = (row.get("relevance_score") or "").strip()
        if not score_raw:
            invalid_scores.append((i + 1, "(empty)"))
            continue
        try:
            score = float(score_raw)
            if not (0 <= score <= 100):
                invalid_scores.append((i + 1, score_raw))
        except ValueError:
            invalid_scores.append((i + 1, score_raw))
    if invalid_scores:
        sample = invalid_scores[:5]
        issues.append(
            f"INVALID relevance_score on {len(invalid_scores)} rows "
            f"(must be 0–100). Sample: {sample}"
        )
        fail_count += 1
    else:
        print(f"  [PASS] relevance_score in range [0, 100] on all rows")
        pass_count += 1

    # Check 4: authority_tier valid values (1, 2, 3, 4 or empty)
    invalid_tiers: list[tuple[int, str]] = []
    for i, row in enumerate(rows):
        tier_raw = (row.get("authority_tier") or "").strip()
        if tier_raw not in VALID_AUTHORITY_TIERS:
            invalid_tiers.append((i + 1, tier_raw))
    if invalid_tiers:
        sample = invalid_tiers[:5]
        issues.append(
            f"INVALID authority_tier on {len(invalid_tiers)} rows "
            f"(must be 1–4 or empty). Sample: {sample}"
        )
        fail_count += 1
    else:
        print(f"  [PASS] authority_tier valid on all rows")
        pass_count += 1

    # Check 5: target_type valid values
    invalid_types: list[tuple[int, str]] = []
    for i, row in enumerate(rows):
        tt = (row.get("target_type") or "").strip().lower()
        if tt and tt not in VALID_TARGET_TYPES:
            invalid_types.append((i + 1, tt))
    if invalid_types:
        sample = invalid_types[:5]
        issues.append(
            f"INVALID target_type on {len(invalid_types)} rows "
            f"(must be: {', '.join(sorted(VALID_TARGET_TYPES))} or empty). Sample: {sample}"
        )
        fail_count += 1
    else:
        print(f"  [PASS] target_type valid on all rows")
        pass_count += 1

    # Check 6: no duplicate person_id values
    all_pids: list[str] = [
        (row.get("person_id") or "").strip()
        for row in rows
        if (row.get("person_id") or "").strip()
    ]
    seen_pids: set[str] = set()
    dupe_pids: list[str] = []
    for pid in all_pids:
        if pid in seen_pids:
            dupe_pids.append(pid)
        seen_pids.add(pid)
    if dupe_pids:
        sample = dupe_pids[:5]
        issues.append(
            f"DUPLICATE person_id values: {len(dupe_pids)} duplicates found. "
            f"Sample: {sample}"
        )
        fail_count += 1
    else:
        print(f"  [PASS] All person_id values are unique")
        pass_count += 1

    # Check 7: firm_id non-empty
    empty_firm_ids = [
        i + 1
        for i, row in enumerate(rows)
        if not (row.get("firm_id") or "").strip()
    ]
    if empty_firm_ids:
        sample = empty_firm_ids[:5]
        issues.append(
            f"EMPTY firm_id on {len(empty_firm_ids)} rows (first rows: {sample})"
        )
        fail_count += 1
    else:
        print(f"  [PASS] firm_id is non-empty on all rows")
        pass_count += 1

    # Check 8: person_name non-empty
    empty_names = [
        i + 1
        for i, row in enumerate(rows)
        if not (row.get("person_name") or "").strip()
    ]
    if empty_names:
        sample = empty_names[:5]
        issues.append(
            f"EMPTY person_name on {len(empty_names)} rows (first rows: {sample})"
        )
        fail_count += 1
    else:
        print(f"  [PASS] person_name is non-empty on all rows")
        pass_count += 1

    # Summary
    print()
    print("-" * 64)
    print(f"  Checks passed : {pass_count}")
    print(f"  Checks failed : {fail_count}")
    print()

    if issues:
        print("  ISSUES FOUND:")
        for issue in issues:
            print(f"    [FAIL] {issue}")
        print()
        print("  Overall: FAIL")
        print("=" * 64)
        print()
        return 1
    else:
        print("  Overall: PASS — output file is valid")
        print("=" * 64)
        print()
        return 0


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    """Build and return the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="altuva-leadgen",
        description="Altuva Lead Intelligence Engine",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m src.cli run --input data/input_firms.csv
  python -m src.cli run --input data/input_firms.csv --out data/outputs/people.csv --mode api --enrich true
  python -m src.cli dry-run --input data/input_firms.csv
  python -m src.cli validate --input data/outputs/people.csv
""",
    )

    subparsers = parser.add_subparsers(
        dest="command",
        metavar="COMMAND",
    )
    subparsers.required = True

    # -----------------------------------------------------------------------
    # Subcommand: run
    # -----------------------------------------------------------------------
    run_parser = subparsers.add_parser(
        "run",
        help="Run the full lead intelligence pipeline.",
        description="Run the full Altuva Lead Intelligence pipeline end-to-end.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    run_parser.add_argument(
        "--input",
        required=True,
        metavar="PATH",
        help="Path to input CSV (required columns: firm_name, target_type).",
    )
    run_parser.add_argument(
        "--out",
        default="data/outputs/people.csv",
        metavar="PATH",
        help="Output people.csv path. Parent dir is used as output_dir. Default: data/outputs/people.csv",
    )
    run_parser.add_argument(
        "--mode",
        choices=["safe", "api"],
        default="safe",
        metavar="MODE",
        help="safe = no API keys required (default). api = enrichment APIs enabled.",
    )
    run_parser.add_argument(
        "--max-per-firm",
        type=int,
        default=50,
        metavar="N",
        dest="max_per_firm",
        help="Maximum final candidates per firm. Default: 50.",
    )
    run_parser.add_argument(
        "--min-score",
        type=int,
        default=70,
        metavar="N",
        dest="min_score",
        help="Minimum relevance score (0–100) to include a candidate. Default: 70.",
    )
    run_parser.add_argument(
        "--cache",
        type=_bool_arg,
        default=True,
        metavar="BOOL",
        help="Cache source fetch results. true|false. Default: true.",
    )
    run_parser.add_argument(
        "--enrich",
        type=_bool_arg,
        default=None,
        metavar="BOOL",
        help="Enable contact enrichment API calls. true|false. Default: false (safe), true (api).",
    )
    run_parser.add_argument(
        "--emit-normalized",
        type=_bool_arg,
        default=True,
        metavar="BOOL",
        dest="emit_normalized",
        help="Emit normalized output tables (people_core, people_sources, people_contacts, keywords). Default: true.",
    )
    run_parser.add_argument(
        "--include-gated",
        type=_bool_arg,
        default=False,
        metavar="BOOL",
        dest="include_gated",
        help="Include US-gate-failed rows in final output. Default: false.",
    )
    run_parser.add_argument(
        "--review-queue",
        type=_bool_arg,
        default=True,
        metavar="BOOL",
        dest="review_queue",
        help="Write review_queue.csv for flagged candidates. Default: true.",
    )
    run_parser.add_argument(
        "--verbose-report",
        type=_bool_arg,
        default=True,
        metavar="BOOL",
        dest="verbose_report",
        help="Print 'What to send Lina' summary after run. Default: true.",
    )
    run_parser.set_defaults(func=cmd_run)

    # -----------------------------------------------------------------------
    # Subcommand: dry-run
    # -----------------------------------------------------------------------
    dry_run_parser = subparsers.add_parser(
        "dry-run",
        help="Show what would be done for each firm without making requests.",
        description=(
            "Print a dry-run plan showing sources and queries for each input firm. "
            "No network requests are made."
        ),
    )
    dry_run_parser.add_argument(
        "--input",
        required=True,
        metavar="PATH",
        help="Path to input CSV (required columns: firm_name, target_type).",
    )
    dry_run_parser.set_defaults(func=cmd_dry_run)

    # -----------------------------------------------------------------------
    # Subcommand: validate
    # -----------------------------------------------------------------------
    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate an existing people.csv output file.",
        description=(
            "Check a people.csv output for structural validity: required columns, "
            "non-empty person_id, relevance_score in range, authority_tier values."
        ),
    )
    validate_parser.add_argument(
        "--input",
        required=True,
        metavar="PATH",
        help="Path to people.csv file to validate.",
    )
    validate_parser.set_defaults(func=cmd_validate)

    return parser


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> None:
    """
    Main CLI entry point.

    Args:
        argv: Argument list (defaults to sys.argv[1:] when None).
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    # Dispatch to subcommand handler
    exit_code: int = args.func(args)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
