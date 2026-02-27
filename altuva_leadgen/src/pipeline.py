"""
Altuva Lead Intelligence Pipeline
Staged, auditable pipeline: Entity Resolution → Raw Capture → Extraction →
Scoring → QA → Enrichment → Output → Analysis
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Optional heavy dependencies — imported lazily so the module loads even if
# some packages are missing.
# ---------------------------------------------------------------------------

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PEOPLE_CSV_COLUMNS = [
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

PEOPLE_CORE_COLUMNS = [
    "person_id",
    "firm_id",
    "person_name",
    "title_normalized",
    "role_bucket",
    "relevance_score",
    "authority_tier",
    "retrieval_date",
]

PEOPLE_SOURCES_COLUMNS = [
    "person_id",
    "source_url",
    "source_type",
    "authority_tier_for_source",
    "retrieved_at",
    "parse_success",
]

PEOPLE_CONTACTS_COLUMNS = [
    "person_id",
    "email_inferred",
    "email_confidence",
    "email_method",
    "email_domain",
    "linkedin_url",
    "phone",
    "email_source",
]

KEYWORDS_COLUMNS = [
    "person_id",
    "firm_id",
    "keyword",
    "keyword_type",
    "matched_in_title",
    "matched_in_bio",
]

FIRMS_CSV_COLUMNS = [
    "firm_id",
    "firm_normalized",
    "firm_domain",
    "target_type",
    "ticker",
    "exchange",
    "region",
    "edgar_cik",
    "ir_url",
    "run_id",
    "sources_fetched_count",
    "candidates_raw_count",
    "candidates_final_count",
]

RAW_SOURCES_COLUMNS = [
    "firm_id",
    "source_type",
    "source_url",
    "http_status",
    "content_length",
    "parse_success",
    "retrieved_at",
    "notes",
]


# ---------------------------------------------------------------------------
# Stub classes for modules not yet implemented
# ---------------------------------------------------------------------------


class _StubPersonExtractor:
    """Fallback extractor when the real module is absent."""

    def extract_from_raw_candidates(self, raw_candidates: list[dict]) -> list[dict]:
        return raw_candidates


class _StubRelevanceScorer:
    """Fallback scorer."""

    def score_candidate(self, candidate: dict, firm: dict) -> dict:
        candidate.setdefault("relevance_score", 50)
        candidate.setdefault("score_breakdown_title", 0)
        candidate.setdefault("score_breakdown_keyword", 0)
        candidate.setdefault("score_breakdown_authority", 0)
        candidate.setdefault("score_breakdown_location", 0)
        candidate.setdefault("score_breakdown_cross_validation", 0)
        return candidate


class _StubPersonDeduplicator:
    """Fallback deduplicator."""

    def dedupe_firm_candidates(self, candidates: list[dict]) -> list[dict]:
        seen: dict[str, dict] = {}
        for c in candidates:
            key = (
                c.get("firm_id", ""),
                (c.get("person_name") or "").strip().lower(),
            )
            if key not in seen:
                seen[key] = c
        return list(seen.values())


class _StubQAEngine:
    """Fallback QA engine."""

    def run_qa(
        self,
        candidates: list[dict],
        firm: dict,
        min_score: int = 0,
        include_gated: bool = False,
    ) -> tuple[list[dict], dict, list[dict]]:
        final = []
        flagged: list[dict] = []
        us_gate_failed = 0
        low_score_removed = 0

        for c in candidates:
            score = c.get("relevance_score", 0)
            if score < min_score:
                low_score_removed += 1
                continue
            # US gate for structured_credit
            if (
                firm.get("target_type") == "structured_credit"
                and not include_gated
                and not c.get("us_signal")
            ):
                c["qa_us_gate_failed"] = True
                us_gate_failed += 1
                flagged.append(c)
                continue
            c["qa_us_gate_failed"] = c.get("qa_us_gate_failed", False)
            final.append(c)

        qa_report: dict[str, Any] = {
            "us_gate_failed": us_gate_failed,
            "ambiguous_company": 0,
            "duplicates_removed": 0,
            "low_score_removed": low_score_removed,
            "total_before_qa": len(candidates),
            "total_after_qa": len(final),
        }
        return final, qa_report, flagged


class _StubEmailInferrer:
    """Fallback email inferrer — no network calls."""

    def infer_email(self, candidate: dict, firm: dict) -> dict:
        return candidate


class _StubContactVerifier:
    """Fallback contact verifier."""

    def verify_email_domain(self, candidate: dict) -> dict:
        return candidate


class _StubEnrichmentProvider:
    """Fallback enrichment provider."""

    def enrich(self, candidate: dict) -> dict:
        return candidate


class _StubCoverageAnalyzer:
    """Fallback coverage analyzer."""

    def analyze(self, firms: list[dict], final_candidates: list[dict]) -> list[dict]:
        rows = []
        for firm in firms:
            fid = firm.get("firm_id", "")
            firm_candidates = [
                c for c in final_candidates if c.get("firm_id") == fid
            ]
            rows.append(
                {
                    "firm_id": fid,
                    "firm_normalized": firm.get("firm_normalized", ""),
                    "target_type": firm.get("target_type", ""),
                    "candidates_final": len(firm_candidates),
                    "avg_score": (
                        round(
                            sum(c.get("relevance_score", 0) for c in firm_candidates)
                            / len(firm_candidates),
                            1,
                        )
                        if firm_candidates
                        else 0
                    ),
                }
            )
        return rows

    def build_source_matrix(
        self, firms: list[dict], all_raw_sources: list[dict]
    ) -> list[dict]:
        rows = []
        for firm in firms:
            fid = firm.get("firm_id", "")
            sources = [s for s in all_raw_sources if s.get("firm_id") == fid]
            source_types: dict[str, int] = {}
            for s in sources:
                st = s.get("source_type", "unknown")
                source_types[st] = source_types.get(st, 0) + 1
            rows.append(
                {
                    "firm_id": fid,
                    "firm_normalized": firm.get("firm_normalized", ""),
                    "total_sources": len(sources),
                    **source_types,
                }
            )
        return rows


class _StubBenchmarkAnalyzer:
    """Fallback benchmark/run-summary generator."""

    def generate_run_summary(
        self,
        run_id: str,
        mode: str,
        firms: list[dict],
        all_candidates_raw: list[dict],
        final_candidates: list[dict],
        all_raw_sources: list[dict],
        qa_reports: list[dict],
        elapsed_seconds: float,
        per_firm_stats: dict,
        emails_inferred: int,
        enrichment_hits: int,
        review_queue_count: int,
    ) -> dict:
        firms_with_results = sum(
            1
            for fid in {c.get("firm_id") for c in final_candidates}
            if fid
        )
        total_us_gate = sum(r.get("us_gate_failed", 0) for r in qa_reports)
        total_ambiguous = sum(r.get("ambiguous_company", 0) for r in qa_reports)
        total_dupes = sum(r.get("duplicates_removed", 0) for r in qa_reports)
        total_low = sum(r.get("low_score_removed", 0) for r in qa_reports)

        return {
            "run_id": run_id,
            "run_timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "firms_requested": len(firms),
            "firms_processed": len(firms),
            "firms_with_results": firms_with_results,
            "total_candidates_raw": len(all_candidates_raw),
            "total_candidates_final": len(final_candidates),
            "sources_fetched": len(all_raw_sources),
            "sources_failed": sum(
                1 for s in all_raw_sources if not s.get("parse_success", True)
            ),
            "emails_inferred": emails_inferred,
            "enrichment_hits": enrichment_hits,
            "review_queue_count": review_queue_count,
            "elapsed_seconds": elapsed_seconds,
            "qa_summary": {
                "us_gate_failed": total_us_gate,
                "ambiguous_company": total_ambiguous,
                "duplicates_removed": total_dupes,
                "low_score_removed": total_low,
            },
            "per_firm": per_firm_stats,
        }


# ---------------------------------------------------------------------------
# Source stubs
# ---------------------------------------------------------------------------


class _SourceResult:
    """Encapsulates what a single source fetch returns."""

    def __init__(
        self,
        firm_id: str,
        source_type: str,
        source_url: str,
        http_status: int,
        content: str,
        parse_success: bool,
        raw_candidates: list[dict],
        notes: str = "",
    ):
        self.firm_id = firm_id
        self.source_type = source_type
        self.source_url = source_url
        self.http_status = http_status
        self.content = content
        self.parse_success = parse_success
        self.raw_candidates = raw_candidates
        self.retrieved_at = datetime.now(timezone.utc).isoformat()
        self.notes = notes

    def to_raw_source_row(self) -> dict:
        return {
            "firm_id": self.firm_id,
            "source_type": self.source_type,
            "source_url": self.source_url,
            "http_status": self.http_status,
            "content_length": len(self.content),
            "parse_success": self.parse_success,
            "retrieved_at": self.retrieved_at,
            "notes": self.notes,
        }


def _safe_fetch_source(
    firm: dict,
    source_type: str,
    cache_dir: str,
    use_cache: bool,
    verbose: bool,
) -> _SourceResult:
    """
    Dispatch a source fetch for one firm + source_type combination.
    Returns a _SourceResult with whatever was retrieved (or empty on failure).
    Safe-mode: only uses public, no-auth sources.
    """
    firm_id = firm.get("firm_id", "unknown")
    firm_domain = firm.get("firm_domain") or ""
    ticker = firm.get("ticker") or ""
    edgar_cik = firm.get("edgar_cik") or ""
    exchange = firm.get("exchange") or ""
    base_url = firm.get("base_url") or ""
    firm_normalized = firm.get("firm_normalized", "")

    # Build a deterministic URL for cache lookup
    cache_key = f"{firm_id}_{source_type}"
    cache_path = os.path.join(cache_dir, f"{cache_key}.json")

    if use_cache and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as fh:
                cached = json.load(fh)
            if verbose:
                logger.debug(
                    "Cache hit: firm=%s source=%s", firm_id, source_type
                )
            return _SourceResult(
                firm_id=firm_id,
                source_type=source_type,
                source_url=cached.get("source_url", ""),
                http_status=cached.get("http_status", 200),
                content=cached.get("content", ""),
                parse_success=cached.get("parse_success", True),
                raw_candidates=cached.get("raw_candidates", []),
                notes="from_cache",
            )
        except Exception as exc:
            logger.warning("Cache read failed for %s: %s", cache_path, exc)

    # Attempt the actual fetch based on source_type
    result = _SourceResult(
        firm_id=firm_id,
        source_type=source_type,
        source_url="",
        http_status=0,
        content="",
        parse_success=False,
        raw_candidates=[],
        notes="not_implemented",
    )

    try:
        import requests
        from bs4 import BeautifulSoup

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (compatible; AltuvaLeadgen/1.0; +https://altuva.com)"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        timeout = 30

        if source_type == "sec_edgar":
            # DEF 14A preferred, fall back to 10-K
            if not edgar_cik:
                result.notes = "no_edgar_cik"
                return result
            cik_padded = edgar_cik.lstrip("0").zfill(10)
            search_url = (
                f"https://www.sec.gov/cgi-bin/browse-edgar"
                f"?action=getcompany&CIK={cik_padded}"
                f"&type=DEF+14A&dateb=&owner=include&count=5&search_text="
            )
            resp = requests.get(search_url, headers=headers, timeout=timeout)
            result.source_url = search_url
            result.http_status = resp.status_code
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "lxml")
                filing_links = soup.select("table.tableFile2 a[href*='/Archives/']")
                if not filing_links:
                    # Fallback to 10-K
                    search_url_10k = (
                        f"https://www.sec.gov/cgi-bin/browse-edgar"
                        f"?action=getcompany&CIK={cik_padded}"
                        f"&type=10-K&dateb=&owner=include&count=5&search_text="
                    )
                    resp = requests.get(
                        search_url_10k, headers=headers, timeout=timeout
                    )
                    result.source_url = search_url_10k
                    result.http_status = resp.status_code
                    if resp.status_code == 200:
                        soup = BeautifulSoup(resp.text, "lxml")
                        filing_links = soup.select(
                            "table.tableFile2 a[href*='/Archives/']"
                        )
                # Try to fetch first filing index
                candidates: list[dict] = []
                if filing_links:
                    first_href = filing_links[0].get("href", "")
                    if first_href.startswith("/"):
                        first_href = "https://www.sec.gov" + first_href
                    idx_resp = requests.get(
                        first_href, headers=headers, timeout=timeout
                    )
                    if idx_resp.status_code == 200:
                        idx_soup = BeautifulSoup(idx_resp.text, "lxml")
                        # Extract people from filing
                        candidates = _extract_people_from_sec_html(
                            idx_soup.get_text(" ", strip=True),
                            firm_id,
                            firm_normalized,
                            first_href,
                            source_type,
                        )
                result.content = resp.text[:50000]
                result.parse_success = True
                result.raw_candidates = candidates

        elif source_type == "company_site":
            if not base_url:
                result.notes = "no_base_url"
                return result
            # Try common leadership pages
            candidate_urls = [
                base_url.rstrip("/") + "/about/team",
                base_url.rstrip("/") + "/about/leadership",
                base_url.rstrip("/") + "/about",
                base_url.rstrip("/") + "/team",
                base_url.rstrip("/") + "/leadership",
                base_url.rstrip("/") + "/management",
                base_url.rstrip("/") + "/people",
                base_url.rstrip("/") + "/board",
                base_url.rstrip("/") + "/executives",
                base_url.rstrip("/") + "/about-us",
                base_url.rstrip("/") + "/who-we-are",
            ]
            best_content = ""
            best_url = base_url
            best_status = 0
            all_candidates: list[dict] = []
            for try_url in candidate_urls:
                try:
                    r = requests.get(try_url, headers=headers, timeout=timeout)
                    if r.status_code == 200 and len(r.text) > len(best_content):
                        best_content = r.text
                        best_url = try_url
                        best_status = r.status_code
                        soup = BeautifulSoup(r.text, "lxml")
                        page_text = soup.get_text(" ", strip=True)
                        page_cands = _extract_people_from_text(
                            page_text, firm_id, firm_normalized, try_url, source_type
                        )
                        all_candidates.extend(page_cands)
                    time.sleep(0.5)
                except Exception:
                    pass
            result.source_url = best_url
            result.http_status = best_status
            result.content = best_content[:50000]
            result.parse_success = bool(best_content)
            result.raw_candidates = all_candidates

        elif source_type == "web_search":
            # DuckDuckGo HTML search — no API key required
            query = f'"{firm_normalized}" board directors executives leadership site:{firm_domain}' if firm_domain else f'"{firm_normalized}" board directors executives leadership'
            search_url = (
                "https://html.duckduckgo.com/html/"
                f"?q={requests.utils.quote(query)}&kl=us-en"
            )
            resp = requests.get(search_url, headers=headers, timeout=timeout)
            result.source_url = search_url
            result.http_status = resp.status_code
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "lxml")
                text = soup.get_text(" ", strip=True)
                result.content = text[:50000]
                result.parse_success = True
                result.raw_candidates = _extract_people_from_text(
                    text, firm_id, firm_normalized, search_url, source_type
                )

        elif source_type == "hkex_public":
            # HKEX company search
            if not ticker:
                result.notes = "no_ticker"
                return result
            stock_code = ticker.lstrip("0").zfill(5)
            hkex_url = (
                f"https://www.hkexnews.hk/listedco/listconews/SEHK/"
                f"latest_reports.aspx?StockCode={stock_code}"
            )
            resp = requests.get(hkex_url, headers=headers, timeout=timeout)
            result.source_url = hkex_url
            result.http_status = resp.status_code
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "lxml")
                text = soup.get_text(" ", strip=True)
                result.content = text[:50000]
                result.parse_success = True
                result.raw_candidates = _extract_people_from_text(
                    text, firm_id, firm_normalized, hkex_url, source_type
                )

        elif source_type == "dart_fss":
            # DART (KOSDAQ / KRX public disclosure system)
            dart_url = (
                "https://dart.fss.or.kr/dsab007/main.do"
                f"?autoSearch=Y&textCrpNm={requests.utils.quote(firm_normalized)}"
            )
            resp = requests.get(dart_url, headers=headers, timeout=timeout)
            result.source_url = dart_url
            result.http_status = resp.status_code
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "lxml")
                text = soup.get_text(" ", strip=True)
                result.content = text[:50000]
                result.parse_success = True
                result.raw_candidates = _extract_people_from_text(
                    text, firm_id, firm_normalized, dart_url, source_type
                )

        elif source_type == "pdf_annual_report":
            result.notes = "pdf_not_implemented_in_safe_mode"
            result.parse_success = False

        else:
            result.notes = f"unknown_source_type:{source_type}"

    except Exception as exc:
        logger.warning("Source fetch failed firm=%s source=%s: %s", firm_id, source_type, exc)
        result.notes = str(exc)[:200]

    # Cache the result
    if use_cache and result.parse_success:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "source_url": result.source_url,
                        "http_status": result.http_status,
                        "content": result.content,
                        "parse_success": result.parse_success,
                        "raw_candidates": result.raw_candidates,
                    },
                    fh,
                    indent=2,
                    ensure_ascii=False,
                )
        except Exception as exc:
            logger.warning("Cache write failed: %s", exc)

    return result


# ---------------------------------------------------------------------------
# Minimal person-extraction helpers (used by _safe_fetch_source)
# ---------------------------------------------------------------------------


_NAME_RE = re.compile(
    r"\b([A-Z][a-z'-]{1,20}(?:\s+(?:de\s+|van\s+|von\s+|bin\s+)?[A-Z][a-z'-]{1,20}){1,4})\b"
)

_TITLE_SIGNALS = [
    "chief executive officer", "ceo", "chief financial officer", "cfo",
    "chief investment officer", "cio", "chief operating officer", "coo",
    "chief risk officer", "cro", "chief credit officer",
    "managing director", "executive director", "board director",
    "independent director", "non-executive director", "ined", "ned",
    "chairman", "chairwoman", "chairperson", "vice chairman",
    "president", "managing partner", "general partner",
    "partner", "principal", "vice president", "svp", "evp",
    "portfolio manager", "head of", "co-head",
    "director", "secretary", "treasurer",
]

_TITLE_RE = re.compile(
    r"(" + "|".join(re.escape(t) for t in _TITLE_SIGNALS) + r")",
    re.IGNORECASE,
)


def _extract_people_from_sec_html(
    text: str,
    firm_id: str,
    firm_normalized: str,
    source_url: str,
    source_type: str,
) -> list[dict]:
    """Extract person candidates from SEC filing text."""
    return _extract_people_from_text(text, firm_id, firm_normalized, source_url, source_type)


def _extract_people_from_text(
    text: str,
    firm_id: str,
    firm_normalized: str,
    source_url: str,
    source_type: str,
) -> list[dict]:
    """
    Heuristic person extractor from free text.
    Finds NAME + TITLE co-occurrences within a sliding window.
    Returns a list of raw candidate dicts.
    """
    candidates: list[dict] = []
    # Find all title positions
    title_matches = list(_TITLE_RE.finditer(text))
    for tm in title_matches:
        title_str = tm.group(0)
        window_start = max(0, tm.start() - 200)
        window_end = min(len(text), tm.end() + 200)
        window = text[window_start:window_end]
        name_matches = list(_NAME_RE.finditer(window))
        if not name_matches:
            continue
        # Pick closest name
        title_pos_in_window = tm.start() - window_start
        best_name_match = min(
            name_matches,
            key=lambda m: abs(m.start() - title_pos_in_window),
        )
        name_str = best_name_match.group(0)
        # Minimal noise filter
        if len(name_str.split()) < 2:
            continue
        # Skip obviously non-person names
        noise_words = {
            "Annual Report", "Board Directors", "United States", "New York",
            "Hong Kong", "Los Angeles", "San Francisco", "Chief Executive",
            "Managing Director", "Executive Director",
        }
        if name_str in noise_words:
            continue
        snippet = window.strip()[:300]
        content_hash = hashlib.md5(
            f"{firm_id}:{name_str}:{title_str}".encode()
        ).hexdigest()
        candidate: dict[str, Any] = {
            "person_id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "firm_normalized": firm_normalized,
            "person_name": name_str,
            "person_name_original": name_str,
            "title_original": title_str,
            "title_normalized": title_str.lower().strip(),
            "title_alt": "",
            "source_best": source_type,
            "source_urls": source_url,
            "source_types": source_type,
            "extracted_text_span": snippet,
            "bio_snippet": "",
            "location_raw": "",
            "us_signal": False,
            "linkedin_url": "",
            "phone": "",
            "email_inferred": "",
            "email_confidence": "",
            "email_method": "",
            "email_domain": "",
            "email_source": "",
            "merged_from": "",
            "retrieval_date": datetime.now(timezone.utc).date().isoformat(),
            "content_hash": content_hash,
        }
        candidates.append(candidate)
    return candidates


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------


def _write_csv(path: str, columns: list[str], rows: list[dict]) -> None:
    """Write rows to a CSV file, filling missing fields with empty string."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=columns,
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in columns})


def _write_jsonl(path: str, records: list[dict]) -> None:
    """Write records to a JSONL file (one JSON object per line)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def _append_jsonl(path: str, records: list[dict]) -> None:
    """Append records to a JSONL file."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def _append_csv_rows(path: str, columns: list[str], rows: list[dict]) -> None:
    """Append rows to an existing CSV (or create with header if absent)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    file_exists = os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=columns,
            extrasaction="ignore",
            lineterminator="\n",
        )
        if not file_exists:
            writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in columns})


def _append_run_log(log_path: str, message: str) -> None:
    """Append a timestamped line to run.log."""
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(f"[{ts}] {message}\n")


# ---------------------------------------------------------------------------
# Entity resolution helpers
# ---------------------------------------------------------------------------


def _normalize_firm_name(name: str) -> str:
    """Normalize a firm name: strip, collapse whitespace, title-case."""
    name = name.strip()
    name = re.sub(r"\s+", " ", name)
    return name


def _generate_firm_id(name: str) -> str:
    """Generate a slug-style firm_id from a firm name."""
    slug = name.lower()
    slug = re.sub(r"[^a-z0-9]+", "_", slug)
    slug = slug.strip("_")
    slug = re.sub(r"_+", "_", slug)
    return slug[:64]


def _resolve_domain(firm: dict) -> str:
    """Return the domain for a firm, guessing from base_url if not set."""
    if firm.get("firm_domain"):
        return firm["firm_domain"]
    base_url = firm.get("base_url") or ""
    if base_url:
        parsed = urlparse(base_url)
        return parsed.netloc.lstrip("www.") or ""
    return ""


def _sources_for_firm(firm: dict) -> list[str]:
    """
    Return the list of source_types to fetch for a given firm.
    Group A (structured_credit): web_search + company_site
    Group B NASDAQ: sec_edgar + company_site + web_search
    Group B SEHK: hkex_public + company_site + web_search + pdf_annual_report
    Group B KOSDAQ: dart_fss + company_site + web_search + pdf_annual_report
    """
    target_type = firm.get("target_type", "")
    exchange = (firm.get("exchange") or "").upper()

    if target_type == "structured_credit":
        return ["web_search", "company_site"]

    # board_exec
    if exchange in ("NASDAQ", "NASDAQCM", "NASDAQGS", "NASDAQGM"):
        sources = ["sec_edgar", "company_site", "web_search"]
    elif exchange in ("SEHK", "HKEX", "HKEx"):
        sources = ["hkex_public", "company_site", "web_search", "pdf_annual_report"]
    elif exchange in ("KOSDAQ", "KRX", "KSE"):
        sources = ["dart_fss", "company_site", "web_search", "pdf_annual_report"]
    else:
        sources = ["company_site", "web_search"]

    return sources


# ---------------------------------------------------------------------------
# Keyword extraction helper
# ---------------------------------------------------------------------------


def _extract_keywords(candidate: dict, firm_id: str) -> list[dict]:
    """Extract keyword matches from candidate title and bio, returning keyword rows."""
    from src.config import KEYWORD_SIGNALS

    person_id = candidate.get("person_id", "")
    title = (candidate.get("title_normalized") or candidate.get("title_original") or "").lower()
    bio = (candidate.get("bio_snippet") or "").lower()

    rows: list[dict] = []
    seen: set[str] = set()
    for kw in KEYWORD_SIGNALS:
        kw_lower = kw.lower()
        if kw_lower in seen:
            continue
        in_title = kw_lower in title
        in_bio = kw_lower in bio
        if in_title or in_bio:
            kw_type = "both" if (in_title and in_bio) else ("title" if in_title else "bio")
            rows.append(
                {
                    "person_id": person_id,
                    "firm_id": firm_id,
                    "keyword": kw,
                    "keyword_type": kw_type,
                    "matched_in_title": in_title,
                    "matched_in_bio": in_bio,
                }
            )
            seen.add(kw_lower)
    return rows


# ---------------------------------------------------------------------------
# Main pipeline class
# ---------------------------------------------------------------------------


class LeadIntelligencePipeline:
    """
    Staged, auditable lead intelligence pipeline.

    Stages:
      0 - Entity Resolution
      1 - Raw Evidence Capture
      2 - Person Extraction
      3 - Relevance Scoring + Role Taxonomy
      4 - QA / Deduplication
      5 - Contact Enrichment
      6 - Output Generation
      7 - Coverage & Benchmark Analysis
    """

    def __init__(
        self,
        config: dict,
        mode: str = "safe",
        cache: bool = True,
        verbose: bool = True,
    ):
        """
        Initialize the pipeline and all sub-modules.

        Args:
            config: Configuration dict (may include override keys).
            mode: "safe" (no API keys) or "api" (enrichment APIs enabled).
            cache: Whether to cache source fetch results.
            verbose: Whether to emit verbose logging.
        """
        self.config = config
        self.mode = mode
        self.use_cache = cache
        self.verbose = verbose
        self.run_id = str(uuid.uuid4())[:8]
        self._log = logging.getLogger(self.__class__.__name__)
        if verbose:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
            )

        # Import real modules if available, otherwise use stubs.
        # This allows the pipeline to run even before all modules are written.
        try:
            from src.extract.person_extract import PersonExtractor as _PE  # type: ignore
            self.person_extractor = _PE()
        except ImportError:
            self.person_extractor = _StubPersonExtractor()

        try:
            from src.extract.scoring import RelevanceScorer as _RS  # type: ignore
            self.relevance_scorer = _RS()
        except ImportError:
            self.relevance_scorer = _StubRelevanceScorer()

        try:
            from src.extract.dedupe import PersonDeduplicator as _PD  # type: ignore
            self.deduplicator = _PD()
        except ImportError:
            self.deduplicator = _StubPersonDeduplicator()

        try:
            from src.extract.qa import QAEngine as _QA  # type: ignore
            self.qa_engine = _QA()
        except ImportError:
            self.qa_engine = _StubQAEngine()

        try:
            from src.extract.role_taxonomy import RoleTaxonomy as _RT  # type: ignore
            self.role_taxonomy = _RT()
        except ImportError:
            from src.extract.role_taxonomy import RoleTaxonomy
            self.role_taxonomy = RoleTaxonomy()

        try:
            from src.enrich.email_infer import EmailInferrer as _EI  # type: ignore
            self.email_inferrer = _EI()
        except ImportError:
            self.email_inferrer = _StubEmailInferrer()

        try:
            from src.enrich.contact_verify import ContactVerifier as _CV  # type: ignore
            self.contact_verifier = _CV()
        except ImportError:
            self.contact_verifier = _StubContactVerifier()

        try:
            from src.enrich.enrichment import EnrichmentProvider as _EP  # type: ignore
            self.enrichment_provider = _EP()
        except ImportError:
            self.enrichment_provider = _StubEnrichmentProvider()

        try:
            from src.analysis.coverage import CoverageAnalyzer as _CA  # type: ignore
            self.coverage_analyzer = _CA()
        except ImportError:
            self.coverage_analyzer = _StubCoverageAnalyzer()

        try:
            from src.analysis.benchmark import BenchmarkAnalyzer as _BA  # type: ignore
            self.benchmark_analyzer = _BA()
        except ImportError:
            self.benchmark_analyzer = _StubBenchmarkAnalyzer()

        from src.report.render_docs import ReportRenderer
        self.report_renderer = ReportRenderer()

    # ------------------------------------------------------------------
    # Public run method
    # ------------------------------------------------------------------

    def run(
        self,
        input_firms: list[dict],
        output_dir: str,
        options: dict,
    ) -> dict:
        """
        Main orchestrator. Runs all 7 pipeline stages.

        Args:
            input_firms: List of firm dicts from the input CSV. Each dict
                         must have at minimum 'firm_name' and 'target_type'.
            output_dir: Directory where all output files will be written.
            options: Runtime options dict. Keys:
                     max_per_firm (int), min_score (int),
                     emit_normalized (bool), include_gated (bool),
                     review_queue (bool), verbose_report (bool),
                     enrich (bool).

        Returns:
            run_summary dict (same as what BenchmarkAnalyzer.generate_run_summary returns).
        """
        start_time = time.time()
        os.makedirs(output_dir, exist_ok=True)

        # Paths
        cache_dir = os.path.join(output_dir, ".cache")
        os.makedirs(cache_dir, exist_ok=True)

        firms_csv_path = os.path.join(output_dir, "firms.csv")
        raw_candidates_path = os.path.join(output_dir, "raw_candidates.jsonl")
        raw_sources_csv_path = os.path.join(output_dir, "raw_sources.csv")
        people_csv_path = os.path.join(output_dir, "people.csv")
        people_jsonl_path = os.path.join(output_dir, "people.jsonl")
        people_core_path = os.path.join(output_dir, "people_core.csv")
        people_sources_path = os.path.join(output_dir, "people_sources.csv")
        people_contacts_path = os.path.join(output_dir, "people_contacts.csv")
        keywords_path = os.path.join(output_dir, "keywords.csv")
        review_queue_path = os.path.join(output_dir, "review_queue.csv")
        firm_coverage_path = os.path.join(output_dir, "firm_coverage_analysis.csv")
        source_matrix_path = os.path.join(output_dir, "source_matrix.csv")
        run_summary_path = os.path.join(output_dir, "run_summary.json")
        qa_report_path = os.path.join(output_dir, "data_quality_report.json")
        run_log_path = os.path.join(output_dir, "run.log")
        docs_dir = os.path.join(os.path.dirname(output_dir), "docs")

        max_per_firm: int = int(options.get("max_per_firm", 50))
        min_score: int = int(options.get("min_score", 70))
        emit_normalized: bool = bool(options.get("emit_normalized", True))
        include_gated: bool = bool(options.get("include_gated", False))
        do_review_queue: bool = bool(options.get("review_queue", True))
        do_enrich: bool = bool(options.get("enrich", self.mode == "api"))

        _append_run_log(run_log_path, f"=== PIPELINE START run_id={self.run_id} mode={self.mode} ===")
        _append_run_log(run_log_path, f"firms={len(input_firms)} max_per_firm={max_per_firm} min_score={min_score}")

        # ---------------------------------------------------------------
        # Stage 0 — Entity Resolution
        # ---------------------------------------------------------------
        self._log.info("Stage 0: Entity Resolution (%d firms)", len(input_firms))
        _append_run_log(run_log_path, "--- Stage 0: Entity Resolution ---")

        resolved_firms: list[dict] = []
        for raw_firm in input_firms:
            firm = dict(raw_firm)
            # Normalize name
            raw_name = firm.get("firm_name") or firm.get("firm_normalized") or ""
            firm["firm_normalized"] = _normalize_firm_name(raw_name)
            # Generate firm_id if not present
            if not firm.get("firm_id"):
                firm["firm_id"] = _generate_firm_id(firm["firm_normalized"])
            # Resolve domain
            if not firm.get("firm_domain"):
                firm["firm_domain"] = _resolve_domain(firm)
            # Ensure run_id
            firm["run_id"] = self.run_id
            # Initialize counters
            firm.setdefault("sources_fetched_count", 0)
            firm.setdefault("candidates_raw_count", 0)
            firm.setdefault("candidates_final_count", 0)
            resolved_firms.append(firm)
            _append_run_log(
                run_log_path,
                f"  resolved firm_id={firm['firm_id']} normalized={firm['firm_normalized']}"
                f" domain={firm['firm_domain']} target_type={firm.get('target_type','')}",
            )

        # Write firms.csv (initial — will be updated at end)
        _write_csv(firms_csv_path, FIRMS_CSV_COLUMNS, resolved_firms)
        self._log.info("Stage 0 complete: %d firms resolved", len(resolved_firms))

        # ---------------------------------------------------------------
        # Stage 1 — Raw Evidence Capture
        # ---------------------------------------------------------------
        self._log.info("Stage 1: Raw Evidence Capture")
        _append_run_log(run_log_path, "--- Stage 1: Raw Evidence Capture ---")

        # Clear stale outputs from previous runs
        for path in (raw_candidates_path, raw_sources_csv_path):
            if os.path.exists(path):
                os.remove(path)

        all_raw_sources: list[dict] = []
        all_raw_candidates: list[dict] = []

        for firm in resolved_firms:
            firm_id = firm["firm_id"]
            sources = _sources_for_firm(firm)
            firm_raw_candidates: list[dict] = []
            firm_sources_fetched = 0

            _append_run_log(run_log_path, f"  [FIRM START] {firm_id} sources={sources}")

            for source_type in sources:
                self._log.info(
                    "  Fetching firm=%s source=%s", firm_id, source_type
                )
                result = _safe_fetch_source(
                    firm=firm,
                    source_type=source_type,
                    cache_dir=cache_dir,
                    use_cache=self.use_cache,
                    verbose=self.verbose,
                )
                src_row = result.to_raw_source_row()
                all_raw_sources.append(src_row)

                if result.parse_success:
                    firm_sources_fetched += 1

                # Append raw source record to CSV
                _append_csv_rows(raw_sources_csv_path, RAW_SOURCES_COLUMNS, [src_row])

                # Tag candidates with source info
                for c in result.raw_candidates:
                    c.setdefault("firm_id", firm_id)
                    c.setdefault("firm_normalized", firm["firm_normalized"])
                    c.setdefault("target_type", firm.get("target_type", ""))
                    firm_raw_candidates.append(c)

                # Append raw candidates to JSONL
                if result.raw_candidates:
                    _append_jsonl(raw_candidates_path, result.raw_candidates)

                time.sleep(0.2)  # polite delay between sources

            firm["sources_fetched_count"] = firm_sources_fetched
            firm["candidates_raw_count"] = len(firm_raw_candidates)
            all_raw_candidates.extend(firm_raw_candidates)

            _append_run_log(
                run_log_path,
                f"  [FIRM END] {firm_id} sources_fetched={firm_sources_fetched}"
                f" raw_candidates={len(firm_raw_candidates)}",
            )

        self._log.info(
            "Stage 1 complete: %d sources, %d raw candidates",
            len(all_raw_sources),
            len(all_raw_candidates),
        )

        # ---------------------------------------------------------------
        # Stage 2 — Person Extraction
        # ---------------------------------------------------------------
        self._log.info("Stage 2: Person Extraction (%d raw)", len(all_raw_candidates))
        _append_run_log(run_log_path, "--- Stage 2: Person Extraction ---")

        extracted_candidates = self.person_extractor.extract_from_raw_candidates(
            all_raw_candidates
        )
        # Ensure all required provenance fields
        retrieval_date = datetime.now(timezone.utc).date().isoformat()
        for c in extracted_candidates:
            c.setdefault("retrieval_date", retrieval_date)
            c.setdefault("person_id", str(uuid.uuid4()))
            c.setdefault("content_hash", "")

        self._log.info("Stage 2 complete: %d extracted", len(extracted_candidates))

        # ---------------------------------------------------------------
        # Stage 3 — Relevance Scoring + Role Taxonomy
        # ---------------------------------------------------------------
        self._log.info("Stage 3: Relevance Scoring + Role Taxonomy")
        _append_run_log(run_log_path, "--- Stage 3: Relevance Scoring + Role Taxonomy ---")

        # Build firm lookup for fast access
        firm_lookup: dict[str, dict] = {f["firm_id"]: f for f in resolved_firms}

        scored_candidates: list[dict] = []
        for c in extracted_candidates:
            firm = firm_lookup.get(c.get("firm_id", ""), {})
            # Role taxonomy classification
            title = c.get("title_normalized") or c.get("title_original") or ""
            role_bucket = self.role_taxonomy.classify_role(title, firm.get("target_type", ""))
            c["role_bucket"] = role_bucket.value if hasattr(role_bucket, "value") else str(role_bucket)
            # Authority tier (1=highest)
            authority_tier = self._compute_authority_tier(c)
            c["authority_tier"] = authority_tier
            # Cross-validation flag
            c.setdefault("cross_validated", False)
            # Score
            c = self.relevance_scorer.score_candidate(c, firm)
            # US gate signal
            c.setdefault("us_signal", self._detect_us_signal(c))
            scored_candidates.append(c)

        self._log.info("Stage 3 complete: %d scored", len(scored_candidates))

        # ---------------------------------------------------------------
        # Stage 4 — QA / Deduplication
        # ---------------------------------------------------------------
        self._log.info("Stage 4: QA / Deduplication")
        _append_run_log(run_log_path, "--- Stage 4: QA / Deduplication ---")

        final_candidates: list[dict] = []
        all_qa_reports: list[dict] = []
        review_queue: list[dict] = []
        per_firm_stats: dict[str, dict] = {}

        # Process per-firm
        firm_grouped: dict[str, list[dict]] = {}
        for c in scored_candidates:
            fid = c.get("firm_id", "")
            firm_grouped.setdefault(fid, []).append(c)

        for firm in resolved_firms:
            firm_id = firm["firm_id"]
            firm_candidates = firm_grouped.get(firm_id, [])

            # Deduplication
            deduped = self.deduplicator.dedupe_firm_candidates(firm_candidates)

            # QA
            passed, qa_report, flagged = self.qa_engine.run_qa(
                deduped,
                firm,
                min_score=min_score,
                include_gated=include_gated,
            )
            qa_report["firm_id"] = firm_id
            all_qa_reports.append(qa_report)
            review_queue.extend(flagged)

            # Cap per firm
            if len(passed) > max_per_firm:
                passed = sorted(
                    passed,
                    key=lambda x: x.get("relevance_score", 0),
                    reverse=True,
                )[:max_per_firm]

            firm["candidates_final_count"] = len(passed)
            final_candidates.extend(passed)

            per_firm_stats[firm_id] = {
                "firm_normalized": firm.get("firm_normalized", ""),
                "target_type": firm.get("target_type", ""),
                "sources_fetched": firm.get("sources_fetched_count", 0),
                "candidates_raw": firm.get("candidates_raw_count", 0),
                "candidates_final": len(passed),
                "review_queue_count": len(flagged),
            }

            _append_run_log(
                run_log_path,
                f"  [QA] {firm_id}: raw={len(firm_candidates)} deduped={len(deduped)}"
                f" passed={len(passed)} flagged={len(flagged)}"
                f" us_gate_failed={qa_report.get('us_gate_failed', 0)}",
            )

        # Write review queue
        if do_review_queue and review_queue:
            _write_csv(review_queue_path, PEOPLE_CSV_COLUMNS, review_queue)

        self._log.info(
            "Stage 4 complete: %d final, %d flagged", len(final_candidates), len(review_queue)
        )

        # ---------------------------------------------------------------
        # Stage 5 — Contact Enrichment
        # ---------------------------------------------------------------
        self._log.info("Stage 5: Contact Enrichment")
        _append_run_log(run_log_path, "--- Stage 5: Contact Enrichment ---")

        emails_inferred = 0
        enrichment_hits = 0

        for c in final_candidates:
            firm = firm_lookup.get(c.get("firm_id", ""), {})
            # Email inference (always run, regardless of mode)
            c = self.email_inferrer.infer_email(c, firm)
            if c.get("email_inferred"):
                emails_inferred += 1
                # Verify email domain
                c = self.contact_verifier.verify_email_domain(c)
            # Full enrichment (api mode only)
            if do_enrich:
                c = self.enrichment_provider.enrich(c)
                if c.get("enrichment_hit"):
                    enrichment_hits += 1

        self._log.info(
            "Stage 5 complete: %d emails inferred, %d enrichment hits",
            emails_inferred,
            enrichment_hits,
        )

        # ---------------------------------------------------------------
        # Stage 6 — Output Generation
        # ---------------------------------------------------------------
        self._log.info("Stage 6: Output Generation")
        _append_run_log(run_log_path, "--- Stage 6: Output Generation ---")

        # Sort: firm_normalized ASC, role_bucket ASC, authority_tier ASC,
        #       relevance_score DESC, person_name ASC
        def _sort_key(c: dict) -> tuple:
            return (
                (c.get("firm_normalized") or "").lower(),
                (c.get("role_bucket") or ""),
                int(c.get("authority_tier") or 99),
                -int(c.get("relevance_score") or 0),
                (c.get("person_name") or "").lower(),
            )

        final_candidates.sort(key=_sort_key)

        # Write people.csv
        _write_csv(people_csv_path, PEOPLE_CSV_COLUMNS, final_candidates)
        # Write people.jsonl
        _write_jsonl(people_jsonl_path, final_candidates)

        if emit_normalized:
            # people_core.csv
            _write_csv(people_core_path, PEOPLE_CORE_COLUMNS, final_candidates)

            # people_sources.csv — one row per source URL per person
            people_sources_rows: list[dict] = []
            for c in final_candidates:
                source_urls_raw = c.get("source_urls") or ""
                source_types_raw = c.get("source_types") or ""
                urls = [u.strip() for u in str(source_urls_raw).split("|") if u.strip()]
                types = [t.strip() for t in str(source_types_raw).split("|") if t.strip()]
                for i, url in enumerate(urls):
                    st = types[i] if i < len(types) else ""
                    people_sources_rows.append(
                        {
                            "person_id": c.get("person_id", ""),
                            "source_url": url,
                            "source_type": st,
                            "authority_tier_for_source": c.get("authority_tier", ""),
                            "retrieved_at": c.get("retrieval_date", ""),
                            "parse_success": True,
                        }
                    )
            _write_csv(people_sources_path, PEOPLE_SOURCES_COLUMNS, people_sources_rows)

            # people_contacts.csv
            _write_csv(people_contacts_path, PEOPLE_CONTACTS_COLUMNS, final_candidates)

            # keywords.csv
            all_keyword_rows: list[dict] = []
            for c in final_candidates:
                kw_rows = _extract_keywords(c, c.get("firm_id", ""))
                all_keyword_rows.extend(kw_rows)
            _write_csv(keywords_path, KEYWORDS_COLUMNS, all_keyword_rows)

        # Update firms.csv with final counts
        _write_csv(firms_csv_path, FIRMS_CSV_COLUMNS, resolved_firms)

        self._log.info(
            "Stage 6 complete: %d people written to %s", len(final_candidates), people_csv_path
        )

        # ---------------------------------------------------------------
        # Stage 7 — Coverage & Benchmark Analysis
        # ---------------------------------------------------------------
        self._log.info("Stage 7: Coverage & Benchmark Analysis")
        _append_run_log(run_log_path, "--- Stage 7: Coverage & Benchmark Analysis ---")

        elapsed = time.time() - start_time

        # Coverage analysis
        coverage_rows = self.coverage_analyzer.analyze(resolved_firms, final_candidates)
        _write_csv(firm_coverage_path, list(coverage_rows[0].keys()) if coverage_rows else ["firm_id"], coverage_rows)

        # Source matrix
        source_matrix_rows = self.coverage_analyzer.build_source_matrix(resolved_firms, all_raw_sources)
        if source_matrix_rows:
            all_keys: list[str] = []
            seen_keys: set[str] = set()
            for row in source_matrix_rows:
                for k in row.keys():
                    if k not in seen_keys:
                        all_keys.append(k)
                        seen_keys.add(k)
            _write_csv(source_matrix_path, all_keys, source_matrix_rows)

        # Aggregate QA report
        aggregate_qa: dict[str, Any] = {
            "run_id": self.run_id,
            "firms_processed": len(resolved_firms),
            "total_candidates_raw": len(all_raw_candidates),
            "total_candidates_final": len(final_candidates),
            "per_firm_qa": all_qa_reports,
            "totals": {
                "us_gate_failed": sum(r.get("us_gate_failed", 0) for r in all_qa_reports),
                "ambiguous_company": sum(r.get("ambiguous_company", 0) for r in all_qa_reports),
                "duplicates_removed": sum(r.get("duplicates_removed", 0) for r in all_qa_reports),
                "low_score_removed": sum(r.get("low_score_removed", 0) for r in all_qa_reports),
            },
        }

        # Generate run summary
        run_summary = self.benchmark_analyzer.generate_run_summary(
            run_id=self.run_id,
            mode=self.mode,
            firms=resolved_firms,
            all_candidates_raw=all_raw_candidates,
            final_candidates=final_candidates,
            all_raw_sources=all_raw_sources,
            qa_reports=all_qa_reports,
            elapsed_seconds=elapsed,
            per_firm_stats=per_firm_stats,
            emails_inferred=emails_inferred,
            enrichment_hits=enrichment_hits,
            review_queue_count=len(review_queue),
        )

        # Write reports
        self.report_renderer.render_run_summary(run_summary, run_summary_path)
        self.report_renderer.render_data_quality_report(aggregate_qa, qa_report_path)
        self.report_renderer.render_run_log_summary(run_summary, run_log_path)
        try:
            self.report_renderer.update_delivery_docs(run_summary, docs_dir)
        except Exception as exc:
            self._log.warning("Could not update delivery docs: %s", exc)

        _append_run_log(run_log_path, f"=== PIPELINE END elapsed={elapsed:.1f}s final={len(final_candidates)} ===")

        self._log.info(
            "Pipeline complete: run_id=%s elapsed=%.1fs final_candidates=%d",
            self.run_id,
            elapsed,
            len(final_candidates),
        )
        return run_summary

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _compute_authority_tier(self, candidate: dict) -> int:
        """
        Assign authority tier 1–4 based on source type.
        1 = highest (regulatory filing), 4 = lowest (web search).
        """
        source_type = (candidate.get("source_best") or candidate.get("source_types") or "").lower()
        if "sec_edgar" in source_type or "edgar" in source_type:
            return 1
        if "hkex" in source_type or "dart" in source_type or "kosdaq" in source_type:
            return 1
        if "pdf_annual_report" in source_type:
            return 2
        if "company_site" in source_type:
            return 3
        return 4

    def _detect_us_signal(self, candidate: dict) -> bool:
        """
        Return True if any field suggests a US-based person/role.
        """
        us_keywords = [
            "new york", "ny,", "ny ", "nyc", "los angeles", "chicago",
            "san francisco", "boston", "greenwich", "stamford", "connecticut",
            "united states", " usa", "u.s.", "u.s.a.", "manhattan",
            "wall street", "midtown", "downtown manhattan",
        ]
        for field in ("location_raw", "bio_snippet", "extracted_text_span"):
            val = (candidate.get(field) or "").lower()
            if any(kw in val for kw in us_keywords):
                return True
        return False
