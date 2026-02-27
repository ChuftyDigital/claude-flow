"""Person extraction module for lead intelligence."""
import re
import hashlib
import unicodedata
from datetime import datetime, timezone
from typing import Optional
from .role_taxonomy import RoleTaxonomy


# Compiled regex for name normalization and extraction
_NAME_PREFIXES = re.compile(
    r"^(Dr\.?|Mr\.?|Ms\.?|Mrs\.?|Prof\.?|Sir|Dame|Lord|Lady|Mx\.?)\s+",
    re.IGNORECASE,
)
_NON_ALPHA_EXCEPT_HYPHEN = re.compile(r"[^a-zA-Z\s\-\'\.]")
_MULTIPLE_SPACES = re.compile(r"\s{2,}")

# Regex for extracting "Name, Title" or "Name - Title" style patterns from plain text
_NAME_TITLE_COMMA = re.compile(
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4}),\s+([A-Z][A-Za-z\s\-\/&,]+)",
)
_NAME_TITLE_NEWLINE = re.compile(
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4})\n([A-Z][A-Za-z\s\-\/&,]{5,80})",
)

# SEC filing section header
_SEC_OFFICER_SECTION = re.compile(
    r"DIRECTORS\s+AND\s+EXECUTIVE\s+OFFICERS|"
    r"EXECUTIVE\s+OFFICERS\s+AND\s+DIRECTORS|"
    r"OFFICERS\s+AND\s+DIRECTORS",
    re.IGNORECASE,
)

# SEC "Name Age Title" table pattern
_SEC_NAME_AGE_TITLE = re.compile(
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4})\s+(\d{2})\s+([A-Z][A-Za-z\s\-\/&,]{5,100})",
)

# schema.org and vCard regexes for HTML extraction
_SCHEMA_ORG_NAME = re.compile(r'itemprop=["\']name["\'][^>]*>([^<]+)<', re.IGNORECASE)
_SCHEMA_ORG_TITLE = re.compile(r'itemprop=["\']jobTitle["\'][^>]*>([^<]+)<', re.IGNORECASE)
_VCARD_FN = re.compile(r'class=["\'][^"\']*fn[^"\']*["\'][^>]*>([^<]+)<', re.IGNORECASE)
_VCARD_TITLE = re.compile(r'class=["\'][^"\']*title[^"\']*["\'][^>]*>([^<]+)<', re.IGNORECASE)

# Common team/leadership grid HTML patterns
_TEAM_CARD_NAME = re.compile(
    r'<(?:h[1-6]|strong|b|span|div)[^>]*class=["\'][^"\']*(?:name|person|member|leader|executive|team)[^"\']*["\'][^>]*>([^<]{3,60})<',
    re.IGNORECASE,
)
_TEAM_CARD_TITLE = re.compile(
    r'<(?:p|span|div)[^>]*class=["\'][^"\']*(?:title|role|position|job)[^"\']*["\'][^>]*>([^<]{3,100})<',
    re.IGNORECASE,
)

# Pattern for a full name (2-5 capitalized words)
_FULL_NAME_RE = re.compile(
    r"\b([A-Z][a-z\-\']{1,30}(?:\s+[A-Z][a-z\-\']{1,30}){1,4})\b"
)


class PersonExtractor:
    """Extracts person records from raw candidates, HTML, and plain text sources."""

    def __init__(self):
        self._taxonomy = RoleTaxonomy()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def extract_from_raw_candidates(self, raw_candidates: list) -> list:
        """Enrich raw candidate dicts with standardized fields.

        Each raw candidate is expected to have at minimum:
          - name (str)
          - title (str)
          - firm (str or firm_id)
          - source_type (str)
          - source_url (str)

        Args:
            raw_candidates: List of raw candidate dicts from source fetchers.

        Returns:
            List of enriched candidate dicts.
        """
        enriched = []
        for raw in raw_candidates:
            try:
                candidate = self._enrich_raw_candidate(raw)
                enriched.append(candidate)
            except Exception:
                # Skip malformed records; errors should be logged by caller
                pass
        return enriched

    def extract_from_html(self, html: str, url: str, firm_config: dict) -> list:
        """Extract person mentions from an HTML string.

        Attempts three strategies in order:
        1. Structured markup (schema.org Person, vCard)
        2. Common HTML patterns (team grids, person cards)
        3. Regex patterns for "Name, Title" and "Name\\nTitle"

        Args:
            html: Raw HTML string from a fetched page.
            url: The URL from which the HTML was retrieved.
            firm_config: Firm configuration dict.

        Returns:
            List of candidate dicts, each with provenance fields.
        """
        retrieved_at = datetime.now(timezone.utc).isoformat()
        content_hash = hashlib.md5(html.encode("utf-8", errors="replace")).hexdigest()
        source_type = self._infer_source_type(url, firm_config)

        candidates = []

        # Strategy 1: structured markup
        structured = self._extract_schema_org(html, url, source_type, retrieved_at, content_hash, firm_config)
        if structured:
            candidates.extend(structured)

        # Strategy 2: common HTML card patterns
        if not candidates:
            card_based = self._extract_html_cards(html, url, source_type, retrieved_at, content_hash, firm_config)
            candidates.extend(card_based)

        # Strategy 3: regex text patterns
        if not candidates:
            regex_based = self._extract_html_regex(html, url, source_type, retrieved_at, content_hash, firm_config)
            candidates.extend(regex_based)

        return candidates

    def extract_from_text(self, text: str, source_url: str, firm_config: dict) -> list:
        """Extract person mentions from plain text (SEC filings, PDF text).

        Args:
            text: Plain text content of the document.
            source_url: The URL or path of the source document.
            firm_config: Firm configuration dict.

        Returns:
            List of candidate dicts with provenance fields.
        """
        retrieved_at = datetime.now(timezone.utc).isoformat()
        content_hash = hashlib.md5(text.encode("utf-8", errors="replace")).hexdigest()
        source_type = self._infer_source_type(source_url, firm_config)

        candidates = []

        # Try SEC-style section extraction first
        if _SEC_OFFICER_SECTION.search(text):
            sec_candidates = self._extract_sec_officers_section(
                text, source_url, source_type, retrieved_at, content_hash, firm_config
            )
            candidates.extend(sec_candidates)

        # Fall back to generic capitalized name patterns
        if not candidates:
            generic = self._extract_text_name_title(
                text, source_url, source_type, retrieved_at, content_hash, firm_config
            )
            candidates.extend(generic)

        return candidates

    # ------------------------------------------------------------------
    # Internal enrichment helpers
    # ------------------------------------------------------------------

    def _enrich_raw_candidate(self, raw: dict) -> dict:
        """Add normalized and computed fields to a raw candidate record.

        Args:
            raw: Raw candidate dict.

        Returns:
            Enriched candidate dict.
        """
        name = raw.get("name", "") or ""
        title = raw.get("title", "") or ""
        firm = raw.get("firm", "") or raw.get("firm_id", "")
        source_url = raw.get("source_url", "") or ""
        source_type = raw.get("source_type", "") or ""
        bio = raw.get("bio_snippet", "") or raw.get("extracted_text_span", "") or ""

        name_normalized = self._normalize_name(name)
        title_normalized = title.strip()
        firm_id = raw.get("firm_id", self._make_firm_id(firm))
        person_id = self._make_person_id(name_normalized, firm_id)

        role_bucket = self._taxonomy.classify_role(
            title_normalized, raw.get("firm_target_type", "")
        )

        candidate = {
            **raw,
            "person_id": person_id,
            "name_normalized": name_normalized,
            "title_normalized": title_normalized,
            "firm_id": firm_id,
            "role_bucket": role_bucket.value,
            "source_urls": self._as_list(raw.get("source_urls", source_url)),
            "source_type": source_type,
            "extracted_text_span": bio,
            "retrieved_at": raw.get(
                "retrieved_at", datetime.now(timezone.utc).isoformat()
            ),
            "content_hash": raw.get(
                "content_hash",
                hashlib.md5(bio.encode("utf-8", errors="replace")).hexdigest() if bio else "",
            ),
        }
        return candidate

    # ------------------------------------------------------------------
    # HTML extraction strategies
    # ------------------------------------------------------------------

    def _extract_schema_org(
        self,
        html: str,
        url: str,
        source_type: str,
        retrieved_at: str,
        content_hash: str,
        firm_config: dict,
    ) -> list:
        """Extract persons from schema.org Person markup and vCard classes.

        Args:
            html: HTML source string.
            url: Source URL.
            source_type: Inferred source type.
            retrieved_at: ISO timestamp of retrieval.
            content_hash: MD5 hash of source content.
            firm_config: Firm configuration.

        Returns:
            List of candidate dicts.
        """
        candidates = []
        names = _SCHEMA_ORG_NAME.findall(html)
        titles = _SCHEMA_ORG_TITLE.findall(html)

        if names:
            for i, name_raw in enumerate(names):
                name = self._clean_html_text(name_raw)
                title = ""
                if i < len(titles):
                    title = self._clean_html_text(titles[i])
                if not self._is_plausible_name(name):
                    continue
                cand = self._build_candidate(
                    name=name,
                    title=title,
                    url=url,
                    source_type=source_type,
                    retrieved_at=retrieved_at,
                    content_hash=content_hash,
                    span=f"{name}, {title}".strip(", "),
                    firm_config=firm_config,
                )
                candidates.append(cand)
            return candidates

        # vCard fallback
        fn_names = _VCARD_FN.findall(html)
        fn_titles = _VCARD_TITLE.findall(html)
        for i, name_raw in enumerate(fn_names):
            name = self._clean_html_text(name_raw)
            title = ""
            if i < len(fn_titles):
                title = self._clean_html_text(fn_titles[i])
            if not self._is_plausible_name(name):
                continue
            cand = self._build_candidate(
                name=name,
                title=title,
                url=url,
                source_type=source_type,
                retrieved_at=retrieved_at,
                content_hash=content_hash,
                span=f"{name}, {title}".strip(", "),
                firm_config=firm_config,
            )
            candidates.append(cand)

        return candidates

    def _extract_html_cards(
        self,
        html: str,
        url: str,
        source_type: str,
        retrieved_at: str,
        content_hash: str,
        firm_config: dict,
    ) -> list:
        """Extract persons from common person card / team grid HTML patterns.

        Args:
            html: HTML source string.
            url: Source URL.
            source_type: Inferred source type.
            retrieved_at: ISO timestamp of retrieval.
            content_hash: MD5 hash of source content.
            firm_config: Firm configuration.

        Returns:
            List of candidate dicts.
        """
        candidates = []
        names = _TEAM_CARD_NAME.findall(html)
        titles = _TEAM_CARD_TITLE.findall(html)

        for i, name_raw in enumerate(names):
            name = self._clean_html_text(name_raw)
            title = ""
            if i < len(titles):
                title = self._clean_html_text(titles[i])
            if not self._is_plausible_name(name):
                continue
            cand = self._build_candidate(
                name=name,
                title=title,
                url=url,
                source_type=source_type,
                retrieved_at=retrieved_at,
                content_hash=content_hash,
                span=f"{name}, {title}".strip(", "),
                firm_config=firm_config,
            )
            candidates.append(cand)

        return candidates

    def _extract_html_regex(
        self,
        html: str,
        url: str,
        source_type: str,
        retrieved_at: str,
        content_hash: str,
        firm_config: dict,
    ) -> list:
        """Extract persons from HTML using generic Name, Title regex patterns.

        Strips HTML tags first, then applies text-based patterns.

        Args:
            html: HTML source string.
            url: Source URL.
            source_type: Inferred source type.
            retrieved_at: ISO timestamp of retrieval.
            content_hash: MD5 hash of source content.
            firm_config: Firm configuration.

        Returns:
            List of candidate dicts.
        """
        # Strip HTML tags to get readable text
        plain = re.sub(r"<[^>]+>", " ", html)
        plain = re.sub(r"&nbsp;", " ", plain)
        plain = re.sub(r"&amp;", "&", plain)
        plain = re.sub(r"&lt;", "<", plain)
        plain = re.sub(r"&gt;", ">", plain)
        plain = _MULTIPLE_SPACES.sub(" ", plain)

        return self._extract_text_name_title(
            plain, url, source_type, retrieved_at, content_hash, firm_config
        )

    # ------------------------------------------------------------------
    # Text extraction strategies
    # ------------------------------------------------------------------

    def _extract_sec_officers_section(
        self,
        text: str,
        source_url: str,
        source_type: str,
        retrieved_at: str,
        content_hash: str,
        firm_config: dict,
    ) -> list:
        """Parse SEC-style 'Directors and Executive Officers' sections.

        Finds the section header and extracts Name/Age/Title rows,
        as well as paragraph-style officer descriptions.

        Args:
            text: Full document text.
            source_url: Source URL or path.
            source_type: Inferred source type.
            retrieved_at: ISO timestamp.
            content_hash: MD5 hash.
            firm_config: Firm configuration.

        Returns:
            List of candidate dicts.
        """
        candidates = []

        # Find section start
        m = _SEC_OFFICER_SECTION.search(text)
        if not m:
            return candidates

        section_text = text[m.start():]

        # Try "Name Age Title" table rows
        for match in _SEC_NAME_AGE_TITLE.finditer(section_text):
            name_raw = match.group(1).strip()
            title_raw = match.group(3).strip()
            if not self._is_plausible_name(name_raw):
                continue
            span = match.group(0).strip()
            cand = self._build_candidate(
                name=name_raw,
                title=title_raw,
                url=source_url,
                source_type=source_type,
                retrieved_at=retrieved_at,
                content_hash=content_hash,
                span=span,
                firm_config=firm_config,
            )
            candidates.append(cand)

        # Try comma-separated "Name, Title" within section
        if not candidates:
            for match in _NAME_TITLE_COMMA.finditer(section_text):
                name_raw = match.group(1).strip()
                title_raw = match.group(2).strip()
                if not self._is_plausible_name(name_raw):
                    continue
                span = match.group(0).strip()
                cand = self._build_candidate(
                    name=name_raw,
                    title=title_raw,
                    url=source_url,
                    source_type=source_type,
                    retrieved_at=retrieved_at,
                    content_hash=content_hash,
                    span=span,
                    firm_config=firm_config,
                )
                candidates.append(cand)

        return candidates

    def _extract_text_name_title(
        self,
        text: str,
        source_url: str,
        source_type: str,
        retrieved_at: str,
        content_hash: str,
        firm_config: dict,
    ) -> list:
        """Generic extraction from plain text using name/title regex patterns.

        Tries "Name, Title" comma pattern and "Name\\nTitle" newline pattern.

        Args:
            text: Plain text string.
            source_url: Source URL.
            source_type: Inferred source type.
            retrieved_at: ISO timestamp.
            content_hash: MD5 hash.
            firm_config: Firm configuration.

        Returns:
            List of candidate dicts.
        """
        candidates = []
        seen_names = set()

        # Name, Title comma pattern
        for match in _NAME_TITLE_COMMA.finditer(text):
            name_raw = match.group(1).strip()
            title_raw = match.group(2).strip()
            if not self._is_plausible_name(name_raw):
                continue
            key = self._normalize_name(name_raw)
            if key in seen_names:
                continue
            seen_names.add(key)
            span = match.group(0).strip()
            cand = self._build_candidate(
                name=name_raw,
                title=title_raw,
                url=source_url,
                source_type=source_type,
                retrieved_at=retrieved_at,
                content_hash=content_hash,
                span=span,
                firm_config=firm_config,
            )
            candidates.append(cand)

        # Name\nTitle newline pattern
        for match in _NAME_TITLE_NEWLINE.finditer(text):
            name_raw = match.group(1).strip()
            title_raw = match.group(2).strip()
            if not self._is_plausible_name(name_raw):
                continue
            key = self._normalize_name(name_raw)
            if key in seen_names:
                continue
            seen_names.add(key)
            span = match.group(0).strip()
            cand = self._build_candidate(
                name=name_raw,
                title=title_raw,
                url=source_url,
                source_type=source_type,
                retrieved_at=retrieved_at,
                content_hash=content_hash,
                span=span,
                firm_config=firm_config,
            )
            candidates.append(cand)

        return candidates

    # ------------------------------------------------------------------
    # Candidate building
    # ------------------------------------------------------------------

    def _build_candidate(
        self,
        name: str,
        title: str,
        url: str,
        source_type: str,
        retrieved_at: str,
        content_hash: str,
        span: str,
        firm_config: dict,
    ) -> dict:
        """Construct a standardized candidate dict from extracted fields.

        Args:
            name: Raw extracted name string.
            title: Raw extracted title string.
            url: Source URL.
            source_type: Source type identifier.
            retrieved_at: ISO retrieval timestamp.
            content_hash: MD5 of source content.
            span: The extracted text span for provenance.
            firm_config: Firm configuration dict.

        Returns:
            Standardized candidate dict.
        """
        name_normalized = self._normalize_name(name)
        title_normalized = title.strip()
        firm_id = firm_config.get("firm_id", "")
        person_id = self._make_person_id(name_normalized, firm_id)
        firm_target_type = firm_config.get("target_type", "")

        role_bucket = self._taxonomy.classify_role(title_normalized, firm_target_type)

        return {
            "person_id": person_id,
            "name": name,
            "name_normalized": name_normalized,
            "title": title,
            "title_normalized": title_normalized,
            "firm_id": firm_id,
            "firm_normalized": firm_config.get("firm_normalized", firm_config.get("name", "")),
            "role_bucket": role_bucket.value,
            "source_url": url,
            "source_urls": [url],
            "source_type": source_type,
            "extracted_text_span": span,
            "retrieved_at": retrieved_at,
            "content_hash": content_hash,
            "bio_snippet": "",
            "email_inferred": None,
            "cross_validated": False,
        }

    # ------------------------------------------------------------------
    # Utility helpers
    # ------------------------------------------------------------------

    def _normalize_name(self, name: str) -> str:
        """Normalize a person's name for deduplication comparison.

        Strips prefixes (Dr., Mr., etc.), normalizes unicode, removes extra
        whitespace, and lowercases.

        Args:
            name: Raw name string.

        Returns:
            Normalized lowercase name string.
        """
        if not name:
            return ""
        # Normalize unicode (e.g., accented characters)
        name = unicodedata.normalize("NFKD", name)
        name = name.encode("ascii", "ignore").decode("ascii")
        # Strip honorific prefixes
        name = _NAME_PREFIXES.sub("", name)
        # Remove non-alpha except hyphens and apostrophes
        name = _NON_ALPHA_EXCEPT_HYPHEN.sub(" ", name)
        name = _MULTIPLE_SPACES.sub(" ", name)
        return name.strip().lower()

    def _make_person_id(self, name_normalized: str, firm_id: str) -> str:
        """Create a stable person ID hash from normalized name and firm.

        Args:
            name_normalized: Normalized lowercase name.
            firm_id: Firm identifier string.

        Returns:
            MD5 hex digest string as person ID.
        """
        raw = f"{name_normalized}|{firm_id}".encode("utf-8")
        return hashlib.md5(raw).hexdigest()

    def _make_firm_id(self, firm_name: str) -> str:
        """Create a firm ID from a firm name string.

        Args:
            firm_name: Raw firm name.

        Returns:
            MD5 hex digest of lowercased firm name.
        """
        normalized = firm_name.strip().lower()
        return hashlib.md5(normalized.encode("utf-8")).hexdigest()

    def _infer_source_type(self, url: str, firm_config: dict) -> str:
        """Infer a source_type label from the URL and firm config.

        Args:
            url: The source URL.
            firm_config: Firm configuration dict (may contain source_type hint).

        Returns:
            Source type string.
        """
        if firm_config.get("source_type"):
            return firm_config["source_type"]

        url_lower = (url or "").lower()

        if "sec.gov" in url_lower:
            if "def14a" in url_lower or "proxy" in url_lower:
                return "sec_edgar_def14a"
            return "sec_edgar_10k"
        if "hkex" in url_lower or "hkexnews" in url_lower:
            if "annual" in url_lower:
                return "hkex_annual_report"
            return "hkex_ir_site"
        if "kind.krx" in url_lower or "dart.fss" in url_lower or "kosdaq" in url_lower:
            if "annual" in url_lower:
                return "kosdaq_annual_report"
            return "kosdaq_ir_site"
        if "linkedin.com" in url_lower:
            return "linkedin"
        if "/leadership" in url_lower or "/team" in url_lower or "/management" in url_lower:
            return "company_site_leadership"
        if "/board" in url_lower or "/directors" in url_lower:
            return "company_site_board"

        return "web_search_snippet"

    def _is_plausible_name(self, name: str) -> bool:
        """Check whether a string looks like a plausible person name.

        Must have 2+ words, no digits, reasonable length.

        Args:
            name: Candidate name string.

        Returns:
            True if plausible, False otherwise.
        """
        if not name:
            return False
        name = name.strip()
        if len(name) < 5 or len(name) > 80:
            return False
        if re.search(r"\d", name):
            return False
        words = name.split()
        if len(words) < 2:
            return False
        # Each word should start with a capital letter (or be a small connector)
        connectors = {"and", "the", "of", "de", "van", "von", "del", "da", "la", "le"}
        real_words = [w for w in words if w.lower() not in connectors]
        if not all(w[0].isupper() for w in real_words if w):
            return False
        return True

    def _clean_html_text(self, text: str) -> str:
        """Remove residual HTML tags and normalize whitespace from a text fragment.

        Args:
            text: Potentially HTML-containing string.

        Returns:
            Cleaned plain text string.
        """
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"&nbsp;", " ", text)
        text = re.sub(r"&amp;", "&", text)
        text = re.sub(r"&lt;", "<", text)
        text = re.sub(r"&gt;", ">", text)
        text = _MULTIPLE_SPACES.sub(" ", text)
        return text.strip()

    def _as_list(self, value) -> list:
        """Ensure a value is returned as a list.

        Args:
            value: A string, list, or None.

        Returns:
            A list.
        """
        if value is None:
            return []
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            return [value] if value else []
        return [value]
