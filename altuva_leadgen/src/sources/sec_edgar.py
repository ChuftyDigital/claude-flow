"""
Altuva Lead Intelligence Engine — SEC EDGAR Source Module.

Fetches director and officer information from SEC EDGAR filings (DEF 14A proxy
statements preferred; 10-K annual reports as fallback). Uses the EDGAR
submissions API and full-text search API.

All network I/O is performed through the shared RateLimitedSession. No API key
is required — EDGAR is publicly accessible.

Candidate dict schema (raw):
    firm_id, firm_normalized, candidate_name, candidate_title,
    extracted_text_span, source_url, source_type, parser_method, retrieved_at
"""

import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from ..utils.http import RateLimitedSession, fetch_html, get_with_retry, is_valid_url
from ..normalize import normalize_name, normalize_title

# ---------------------------------------------------------------------------
# EDGAR API endpoints
# ---------------------------------------------------------------------------
_EDGAR_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_EDGAR_EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
_EDGAR_FILING_BASE = "https://www.sec.gov/Archives/edgar/data"
_EDGAR_FILING_INDEX_BASE = "https://www.sec.gov/cgi-bin/browse-edgar"

# Forms in priority order
_PREFERRED_FORMS = ["DEF 14A", "10-K", "20-F", "10-K/A", "DEF 14A/A"]
_DEF14A_FORMS = {"DEF 14A", "DEF 14A/A", "DEFA14A", "DEFM14A", "PRE 14A"}
_ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F"}

# ---------------------------------------------------------------------------
# Regex patterns for person extraction from SEC text format
# ---------------------------------------------------------------------------
# Director table patterns — typically appear as Name, Age, Title, Since
_DIRECTOR_SECTION_HEADERS = re.compile(
    r"(?:Directors?|Board of Directors?|"
    r"Executive Officers?|Officers? and Directors?|"
    r"Management|Named Executive Officers?|"
    r"Nominees? for Director)",
    re.IGNORECASE,
)

# Captures a name-like pattern at start of line (2-4 capitalized words)
_NAME_LINE_PATTERN = re.compile(
    r"^\s*([A-Z][a-z]+(?:\s+(?:van|von|de|del|della|la|le|al|el|bin|binti)?\s*"
    r"[A-Z][a-z]+){1,4})\s*$",
    re.MULTILINE,
)

# "Mr. John Smith, age 55, has served ..."
_NAMED_BIO_PATTERN = re.compile(
    r"(?:Mr\.|Ms\.|Mrs\.|Dr\.|Prof\.)?\s*"
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4})"
    r"\s*,?\s*(?:age\s+\d+|aged?\s+\d+)?\s*[,.]?\s*"
    r"(?:has served|serves?|is|was|currently|joined|has been)",
    re.MULTILINE,
)

# Title extraction: "John Smith — Chief Financial Officer"
_TITLE_AFTER_NAME_PATTERN = re.compile(
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4})\s*[—\-–]\s*"
    r"([A-Za-z ,&/]+(?:Officer|Director|President|Chairman|Manager|"
    r"Partner|Principal|Counsel|Secretary|Treasurer|Head|Vice))",
    re.MULTILINE,
)

# Table row: "  John Smith    56    Director    2018  "
_TABLE_ROW_PATTERN = re.compile(
    r"^\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4})\s{2,}"
    r"(\d{2,3})?\s*"
    r"((?:Chief|Managing|Executive|Independent|Non-Executive|Director|"
    r"President|Chairman|Vice|Officer|Partner|Counsel|Head|Secretary)[^$\n]{0,80})",
    re.MULTILINE,
)

# Standard title keywords for quick detection
_TITLE_KEYWORDS = re.compile(
    r"\b(?:Chief|Managing|Executive|Director|President|Chairman|"
    r"Vice President|Officer|Partner|Principal|Counsel|Secretary|"
    r"Treasurer|Head of|Portfolio Manager)\b",
    re.IGNORECASE,
)


def _zero_pad_cik(cik: str) -> str:
    """Zero-pad a CIK to 10 digits."""
    return str(cik).strip().lstrip("0").zfill(10)


def _now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _make_candidate(
    firm_id: str,
    firm_normalized: str,
    name: str,
    title: str,
    text_span: str,
    source_url: str,
    source_type: str,
    parser_method: str = "rules",
) -> Dict[str, Any]:
    """Build a standardized raw candidate dict."""
    return {
        "firm_id": firm_id,
        "firm_normalized": firm_normalized,
        "candidate_name": normalize_name(name),
        "candidate_title": normalize_title(title),
        "extracted_text_span": text_span[:500] if text_span else "",
        "source_url": source_url,
        "source_type": source_type,
        "parser_method": parser_method,
        "retrieved_at": _now_iso(),
    }


class SECEdgarSource:
    """
    Fetch director and officer data from SEC EDGAR filings.

    Supports two filing types:
    - DEF 14A (proxy statement) — preferred; contains director biographies and
      officer compensation tables.
    - 10-K / 20-F (annual report) — fallback; Item 10 lists directors/officers.

    Only usable for firms with a known EDGAR CIK (Group B firms listed on US
    exchanges). The fetch_for_firm() method returns an empty list for firms
    without a CIK.
    """

    def __init__(
        self,
        session: RateLimitedSession,
        cache_dir: str,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        """
        Initialize SECEdgarSource.

        Args:
            session: Shared RateLimitedSession for HTTP requests.
            cache_dir: Path to local cache directory for storing raw filings.
            logger: Optional logger. A default is created if not provided.
        """
        self._session = session
        self._cache_dir = cache_dir
        self._logger = logger or logging.getLogger(__name__)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_filing_index(self, cik: str) -> List[Dict[str, Any]]:
        """
        Retrieve the list of filings for a given CIK from EDGAR submissions API.

        Uses https://data.sec.gov/submissions/CIK{cik}.json which returns the
        most recent 40 filings directly, plus pagination for older filings.

        Args:
            cik: EDGAR CIK string (will be zero-padded to 10 digits).

        Returns:
            List of dicts: {accession_no, form_type, date_filed, url}
            Returns empty list on error.
        """
        padded_cik = _zero_pad_cik(cik)
        url = _EDGAR_SUBMISSIONS_URL.format(cik=padded_cik)

        self._logger.debug("Fetching EDGAR submissions for CIK %s from %s", cik, url)

        html_str, status, content_type, bytes_len = fetch_html(
            url=url,
            session=self._session,
            logger=self._logger,
        )

        if not html_str or status != 200:
            self._logger.warning(
                "EDGAR submissions fetch failed: CIK=%s status=%d", cik, status
            )
            return []

        try:
            data = json.loads(html_str)
        except json.JSONDecodeError as exc:
            self._logger.error("Failed to parse EDGAR JSON for CIK %s: %s", cik, exc)
            return []

        filings: List[Dict[str, Any]] = []
        recent = data.get("filings", {}).get("recent", {})
        if not recent:
            return []

        accession_numbers = recent.get("accessionNumber", [])
        form_types = recent.get("form", [])
        dates_filed = recent.get("filingDate", [])
        primary_docs = recent.get("primaryDocument", [])

        numeric_cik = str(int(padded_cik))  # Strip leading zeros for URL

        for i, accession_no in enumerate(accession_numbers):
            form_type = form_types[i] if i < len(form_types) else ""
            date_filed = dates_filed[i] if i < len(dates_filed) else ""
            primary_doc = primary_docs[i] if i < len(primary_docs) else ""

            # Normalize accession number for URL construction
            accession_clean = accession_no.replace("-", "")

            if primary_doc:
                filing_url = (
                    f"{_EDGAR_FILING_BASE}/{numeric_cik}"
                    f"/{accession_clean}/{primary_doc}"
                )
            else:
                filing_url = (
                    f"{_EDGAR_FILING_BASE}/{numeric_cik}/{accession_clean}/"
                )

            filings.append(
                {
                    "accession_no": accession_no,
                    "form_type": form_type,
                    "date_filed": date_filed,
                    "url": filing_url,
                }
            )

        self._logger.info(
            "EDGAR: CIK=%s returned %d filings", cik, len(filings)
        )
        return filings

    def get_def14a(self, cik: str) -> Optional[Tuple[str, str]]:
        """
        Retrieve the most recent DEF 14A proxy statement for a CIK.

        Args:
            cik: EDGAR CIK string.

        Returns:
            Tuple of (filing_url, filing_text) or None if not found.
        """
        return self._get_filing_by_forms(cik, _DEF14A_FORMS, "DEF 14A")

    def get_10k(self, cik: str) -> Optional[Tuple[str, str]]:
        """
        Retrieve the most recent 10-K or 20-F annual report for a CIK.

        Args:
            cik: EDGAR CIK string.

        Returns:
            Tuple of (filing_url, filing_text) or None if not found.
        """
        return self._get_filing_by_forms(cik, _ANNUAL_FORMS, "10-K/20-F")

    def get_best_filing(self, cik: str) -> Optional[Tuple[str, str, str]]:
        """
        Retrieve the best available filing for a CIK.

        Preference order: DEF 14A → 10-K → 20-F.

        Args:
            cik: EDGAR CIK string.

        Returns:
            Tuple of (form_type, filing_url, text) or None if nothing found.
        """
        # Try DEF 14A first
        result = self.get_def14a(cik)
        if result:
            url, text = result
            return ("DEF 14A", url, text)

        # Fallback to annual report
        result = self.get_10k(cik)
        if result:
            url, text = result
            # Determine exact form type from URL (best-effort)
            form_type = "20-F" if "20-f" in url.lower() else "10-K"
            return (form_type, url, text)

        return None

    def parse_directors_section(
        self,
        text: str,
        filing_url: str,
    ) -> List[Dict[str, Any]]:
        """
        Extract director candidates from the directors section of a filing.

        Searches for director/board-related section headers, then extracts
        person names and titles using rule-based patterns.

        Args:
            text: Full filing plain text.
            filing_url: Source URL for attribution.

        Returns:
            List of raw candidate dicts (firm_id/firm_normalized set to empty
            strings — caller must populate from firm_config).
        """
        return self._extract_people_from_text(
            text=text,
            filing_url=filing_url,
            section_keywords=[
                "directors",
                "board of directors",
                "director nominees",
                "nominees for director",
                "board members",
            ],
            source_type="sec_edgar_def14a",
        )

    def parse_officers_section(
        self,
        text: str,
        filing_url: str,
    ) -> List[Dict[str, Any]]:
        """
        Extract officer candidates from the officers section of a filing.

        Args:
            text: Full filing plain text.
            filing_url: Source URL for attribution.

        Returns:
            List of raw candidate dicts.
        """
        return self._extract_people_from_text(
            text=text,
            filing_url=filing_url,
            section_keywords=[
                "executive officers",
                "named executive officers",
                "officers",
                "senior management",
                "management team",
            ],
            source_type="sec_edgar_def14a",
        )

    def fetch_for_firm(self, firm_config: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Fetch all available EDGAR candidates for a firm.

        Returns an empty list (with a warning) if the firm has no edgar_cik.
        Combines directors and officers from the best available filing.

        Args:
            firm_config: Firm configuration dict from FIRM_TARGETS.

        Returns:
            List of raw candidate dicts with firm_id and firm_normalized populated.
        """
        cik = firm_config.get("edgar_cik")
        firm_id = firm_config.get("firm_id", "")
        firm_normalized = firm_config.get("firm_normalized", "")

        if not cik:
            self._logger.info(
                "EDGAR: No CIK for firm %s — skipping EDGAR source", firm_normalized
            )
            return []

        self._logger.info(
            "EDGAR: Fetching for firm=%s CIK=%s", firm_normalized, cik
        )

        best = self.get_best_filing(cik)
        if not best:
            self._logger.warning(
                "EDGAR: No usable filings found for CIK=%s (%s)", cik, firm_normalized
            )
            return []

        form_type, filing_url, text = best
        source_type = (
            "sec_edgar_def14a" if "14a" in form_type.lower().replace(" ", "")
            else "sec_edgar_10k"
        )

        self._logger.info(
            "EDGAR: Processing %s filing for %s (%d chars)",
            form_type, firm_normalized, len(text),
        )

        directors = self.parse_directors_section(text, filing_url)
        officers = self.parse_officers_section(text, filing_url)
        all_candidates = directors + officers

        # Populate firm fields and correct source_type
        for candidate in all_candidates:
            candidate["firm_id"] = firm_id
            candidate["firm_normalized"] = firm_normalized
            candidate["source_type"] = source_type

        # Deduplicate by normalized name
        seen_names: set[str] = set()
        deduped: List[Dict[str, Any]] = []
        for c in all_candidates:
            name_key = c["candidate_name"].lower().strip()
            if name_key and name_key not in seen_names:
                seen_names.add(name_key)
                deduped.append(c)

        self._logger.info(
            "EDGAR: firm=%s extracted=%d deduped=%d",
            firm_normalized, len(all_candidates), len(deduped),
        )
        return deduped

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _get_filing_by_forms(
        self,
        cik: str,
        form_set: set[str],
        label: str,
    ) -> Optional[Tuple[str, str]]:
        """
        Find and fetch the most recent filing matching any form in form_set.

        Returns (filing_url, text) or None.
        """
        filings = self.get_filing_index(cik)
        matching = [f for f in filings if f.get("form_type", "").upper() in form_set]

        if not matching:
            self._logger.info("EDGAR: No %s filing found for CIK=%s", label, cik)
            return None

        # Most recent first (filings are returned newest-first by EDGAR)
        target = matching[0]
        url = target["url"]

        self._logger.info(
            "EDGAR: Fetching %s filing from %s", target["form_type"], url
        )

        html_str, status, content_type, bytes_len = fetch_html(
            url=url,
            session=self._session,
            max_bytes=20 * 1024 * 1024,
            logger=self._logger,
        )

        if not html_str or status != 200:
            self._logger.warning(
                "EDGAR: Failed to fetch %s filing: url=%s status=%d",
                label, url, status,
            )
            return None

        # Strip HTML tags to get plain text
        from ..utils.text import strip_html_tags
        text = strip_html_tags(html_str)

        return (url, text)

    def _extract_people_from_text(
        self,
        text: str,
        filing_url: str,
        section_keywords: List[str],
        source_type: str,
    ) -> List[Dict[str, Any]]:
        """
        Extract person candidates from relevant sections of a plain-text filing.

        Locates sections by keyword, then applies multiple regex patterns to
        extract (name, title) pairs. Returns candidates with empty firm fields
        (caller populates them).
        """
        candidates: List[Dict[str, Any]] = []
        seen_names: set[str] = set()

        # Find section boundaries
        section_text = self._extract_relevant_sections(text, section_keywords)
        if not section_text:
            section_text = text  # Fall back to full text

        # Pattern 1: Table rows with name + age + title
        for match in _TABLE_ROW_PATTERN.finditer(section_text):
            name = match.group(1).strip()
            title = match.group(3).strip() if match.group(3) else ""
            if self._looks_like_valid_name(name) and title:
                span = match.group(0)[:300]
                key = name.lower()
                if key not in seen_names:
                    seen_names.add(key)
                    candidates.append(
                        _make_candidate(
                            firm_id="",
                            firm_normalized="",
                            name=name,
                            title=title,
                            text_span=span,
                            source_url=filing_url,
                            source_type=source_type,
                            parser_method="rules",
                        )
                    )

        # Pattern 2: "Name — Title" on a single line
        for match in _TITLE_AFTER_NAME_PATTERN.finditer(section_text):
            name = match.group(1).strip()
            title = match.group(2).strip()
            if self._looks_like_valid_name(name) and title:
                key = name.lower()
                if key not in seen_names:
                    seen_names.add(key)
                    candidates.append(
                        _make_candidate(
                            firm_id="",
                            firm_normalized="",
                            name=name,
                            title=title,
                            text_span=match.group(0)[:300],
                            source_url=filing_url,
                            source_type=source_type,
                            parser_method="rules",
                        )
                    )

        # Pattern 3: Bio paragraph starting with "Mr./Ms. Name, age N, ..."
        for match in _NAMED_BIO_PATTERN.finditer(section_text):
            name = match.group(1).strip()
            if self._looks_like_valid_name(name):
                # Attempt to extract title from subsequent text
                end = match.end()
                context = section_text[max(0, match.start() - 50): end + 200]
                title = self._infer_title_from_context(context, name)
                key = name.lower()
                if key not in seen_names:
                    seen_names.add(key)
                    candidates.append(
                        _make_candidate(
                            firm_id="",
                            firm_normalized="",
                            name=name,
                            title=title,
                            text_span=context[:300],
                            source_url=filing_url,
                            source_type=source_type,
                            parser_method="rules",
                        )
                    )

        return candidates

    def _extract_relevant_sections(
        self, text: str, keywords: List[str]
    ) -> str:
        """
        Extract text surrounding headings that match any of the given keywords.

        Returns concatenated section text (up to 15,000 chars per section).
        """
        sections: List[str] = []
        lower_text = text.lower()

        for kw in keywords:
            idx = lower_text.find(kw.lower())
            if idx == -1:
                continue
            # Extract from the keyword occurrence to 15,000 chars forward
            start = max(0, idx - 50)
            end = min(len(text), idx + 15000)
            sections.append(text[start:end])

        return "\n\n".join(sections)

    @staticmethod
    def _looks_like_valid_name(name: str) -> bool:
        """
        Heuristic check: does the string look like a person's name?

        Requires:
        - 2 to 5 space-separated tokens
        - Each token starts with an uppercase letter
        - No tokens that are pure numbers or common non-name words
        """
        if not name or not isinstance(name, str):
            return False

        _STOP_WORDS = {
            "the", "and", "for", "with", "from", "this", "that", "these",
            "those", "item", "table", "page", "section", "note", "exhibit",
            "schedule", "see", "our", "its", "their", "each", "other",
            "fiscal", "year", "annual", "report", "form", "date", "name",
            "age", "title", "since", "term",
        }

        tokens = name.split()
        if not (2 <= len(tokens) <= 5):
            return False

        for token in tokens:
            if not token[0].isupper():
                return False
            if token.lower() in _STOP_WORDS:
                return False
            if re.match(r"^\d+$", token):
                return False

        return True

    @staticmethod
    def _infer_title_from_context(context: str, name: str) -> str:
        """
        Attempt to extract a job title from text following a person's name.

        Looks for title keywords within 200 characters after the name.
        Returns empty string if no title can be inferred.
        """
        # Find name in context
        name_idx = context.lower().find(name.lower())
        if name_idx == -1:
            search_text = context
        else:
            search_text = context[name_idx:]

        # Look for title keywords
        title_match = _TITLE_KEYWORDS.search(search_text[:300])
        if title_match:
            # Extract a reasonable title span
            start = title_match.start()
            end = min(len(search_text), title_match.end() + 60)
            raw_title = search_text[start:end]
            # Truncate at sentence boundary
            for sep in [".", ",", ";", "\n"]:
                if sep in raw_title:
                    raw_title = raw_title[: raw_title.index(sep)]
            return raw_title.strip()

        return ""
