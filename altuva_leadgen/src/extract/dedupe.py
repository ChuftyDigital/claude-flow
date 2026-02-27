"""Person deduplication module for lead intelligence."""
import re
import unicodedata
from typing import Optional

try:
    from rapidfuzz import fuzz
    _RAPIDFUZZ_AVAILABLE = True
except ImportError:
    _RAPIDFUZZ_AVAILABLE = False


# Honorific prefixes to strip before comparison
_NAME_PREFIX_RE = re.compile(
    r"^(Dr\.?|Mr\.?|Ms\.?|Mrs\.?|Prof\.?|Sir|Dame|Lord|Lady|Mx\.?)\s+",
    re.IGNORECASE,
)
_MULTIPLE_SPACES = re.compile(r"\s{2,}")

# Source type ordering: higher index = higher authority (used for primary selection)
_SOURCE_AUTHORITY_ORDER = [
    "linkedin",
    "web_search_snippet",
    "kosdaq_ir_site",
    "hkex_ir_site",
    "company_site_board",
    "company_site_leadership",
    "kosdaq_annual_report",
    "hkex_annual_report",
    "sec_edgar_10k",
    "sec_edgar_def14a",
]


def _source_authority_rank(source_type: str) -> int:
    """Return the authority rank for a source type (higher = more authoritative).

    Args:
        source_type: The source type identifier string.

    Returns:
        Integer rank; unknown source types get rank -1.
    """
    try:
        return _SOURCE_AUTHORITY_ORDER.index(source_type)
    except ValueError:
        return -1


class PersonDeduplicator:
    """Deduplicates person records within a firm using fuzzy name matching.

    Uses rapidfuzz.fuzz.token_sort_ratio for comparison. When duplicates are
    found, merges records keeping the highest-authority source as primary and
    accumulating all source URLs, titles, and source types.
    """

    def __init__(self, threshold: int = 85):
        """Initialize the deduplicator.

        Args:
            threshold: Minimum rapidfuzz token_sort_ratio score (0-100) to
                       consider two names duplicates. Default is 85.
        """
        self.threshold = threshold

    def dedupe_firm_candidates(self, candidates: list) -> list:
        """Deduplicate a list of person candidates, grouped by firm.

        Within each firm group, fuzzy-matches names and merges duplicates.
        Adds merged_from, cross_validated, and title_alt fields to merged
        records.

        Args:
            candidates: List of candidate dicts. Each must have firm_id and
                        name_normalized (or name) fields.

        Returns:
            Deduplicated list of candidate dicts.
        """
        # Group by firm_id
        firms: dict = {}
        for cand in candidates:
            fid = cand.get("firm_id", "__unknown__")
            firms.setdefault(fid, []).append(cand)

        result = []
        for firm_id, firm_candidates in firms.items():
            deduped = self._dedupe_within_firm(firm_candidates)
            result.extend(deduped)

        return result

    def normalize_for_comparison(self, name: str) -> str:
        """Normalize a name for fuzzy comparison.

        Strips honorific prefixes (Dr., Mr., Ms., Prof., etc.), normalizes
        unicode to ASCII, lowercases, and collapses whitespace.

        Args:
            name: Raw person name string.

        Returns:
            Normalized lowercase ASCII name string.
        """
        if not name:
            return ""
        # Unicode normalization — strip accents
        name = unicodedata.normalize("NFKD", name)
        name = name.encode("ascii", "ignore").decode("ascii")
        # Remove honorific prefixes
        name = _NAME_PREFIX_RE.sub("", name)
        # Remove punctuation except hyphens and apostrophes in names
        name = re.sub(r"[^\w\s\-\']", " ", name)
        # Collapse spaces
        name = _MULTIPLE_SPACES.sub(" ", name)
        return name.strip().lower()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _dedupe_within_firm(self, candidates: list) -> list:
        """Find and merge duplicates within a single firm's candidate list.

        Uses a Union-Find approach: compare each pair of candidates with
        fuzzy name matching. Candidates whose normalized names score at or
        above the threshold are grouped together and merged.

        Args:
            candidates: List of candidate dicts for a single firm.

        Returns:
            Merged and deduplicated candidate list for that firm.
        """
        n = len(candidates)
        if n == 0:
            return []
        if n == 1:
            cand = candidates[0]
            cand["merged_from"] = []
            cand["cross_validated"] = False
            cand.setdefault("title_alt", [])
            return [cand]

        # Build normalized names for comparison
        norm_names = [
            self.normalize_for_comparison(
                c.get("name_normalized", "") or c.get("name", "")
            )
            for c in candidates
        ]

        # Union-Find parent array
        parent = list(range(n))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x: int, y: int) -> None:
            rx, ry = find(x), find(y)
            if rx != ry:
                parent[ry] = rx

        # Compare all pairs
        for i in range(n):
            for j in range(i + 1, n):
                score = self._similarity(norm_names[i], norm_names[j])
                if score >= self.threshold:
                    union(i, j)

        # Group candidates by their root
        groups: dict = {}
        for i in range(n):
            root = find(i)
            groups.setdefault(root, []).append(i)

        # Merge each group
        merged_candidates = []
        for root, indices in groups.items():
            group = [candidates[i] for i in indices]
            merged = self._merge_group(group)
            merged_candidates.append(merged)

        return merged_candidates

    def _merge_group(self, group: list) -> dict:
        """Merge a group of duplicate candidate records into a single record.

        The primary record is the one from the highest-authority source.
        All source URLs and titles from duplicates are accumulated.

        Args:
            group: List of candidate dicts that are duplicates of each other.

        Returns:
            Single merged candidate dict.
        """
        if len(group) == 1:
            primary = dict(group[0])
            primary["merged_from"] = []
            primary.setdefault("title_alt", [])
            # Cross-validation needs 2+ distinct source types
            primary["cross_validated"] = False
            return primary

        # Sort by source authority (most authoritative first)
        sorted_group = sorted(
            group,
            key=lambda c: _source_authority_rank(c.get("source_type", "")),
            reverse=True,
        )

        primary = dict(sorted_group[0])
        duplicates = sorted_group[1:]

        # Accumulate data from duplicates
        all_source_urls: list = list(primary.get("source_urls", []) or [])
        if primary.get("source_url") and primary["source_url"] not in all_source_urls:
            all_source_urls.append(primary["source_url"])

        all_titles: list = []
        primary_title = primary.get("title", "") or ""

        all_source_types: set = {primary.get("source_type", "")}
        merged_from: list = []

        for dup in duplicates:
            pid = dup.get("person_id", "")
            if pid and pid != primary.get("person_id", ""):
                merged_from.append(pid)

            # Accumulate source URLs
            dup_urls = dup.get("source_urls", []) or []
            if isinstance(dup_urls, str):
                dup_urls = [dup_urls]
            for u in dup_urls:
                if u and u not in all_source_urls:
                    all_source_urls.append(u)
            dup_url = dup.get("source_url", "")
            if dup_url and dup_url not in all_source_urls:
                all_source_urls.append(dup_url)

            # Accumulate alternate titles
            dup_title = dup.get("title", "") or ""
            if dup_title and dup_title != primary_title and dup_title not in all_titles:
                all_titles.append(dup_title)

            # Track distinct source types for cross-validation
            st = dup.get("source_type", "")
            if st:
                all_source_types.add(st)

            # Merge bio snippet if primary has none
            if not primary.get("extracted_text_span") and dup.get("extracted_text_span"):
                primary["extracted_text_span"] = dup["extracted_text_span"]

        # Determine cross-validation: 2+ distinct source_types
        cross_validated = len(all_source_types) >= 2

        primary["source_urls"] = all_source_urls
        primary["title_alt"] = all_titles
        primary["merged_from"] = merged_from
        primary["cross_validated"] = cross_validated

        return primary

    def _similarity(self, name_a: str, name_b: str) -> float:
        """Compute fuzzy similarity between two normalized names.

        Uses rapidfuzz.fuzz.token_sort_ratio if available, otherwise falls
        back to a simple character-level overlap heuristic.

        Args:
            name_a: First normalized name string.
            name_b: Second normalized name string.

        Returns:
            Similarity score from 0 to 100.
        """
        if not name_a or not name_b:
            return 0.0

        if _RAPIDFUZZ_AVAILABLE:
            return fuzz.token_sort_ratio(name_a, name_b)

        # Fallback: Jaccard similarity on character bigrams
        return self._jaccard_bigram(name_a, name_b) * 100

    def _jaccard_bigram(self, a: str, b: str) -> float:
        """Compute Jaccard similarity on character bigrams as a fuzzy fallback.

        Args:
            a: First string.
            b: Second string.

        Returns:
            Jaccard similarity score between 0.0 and 1.0.
        """
        def bigrams(s: str) -> set:
            return {s[i:i+2] for i in range(len(s) - 1)} if len(s) >= 2 else {s}

        set_a = bigrams(a)
        set_b = bigrams(b)
        if not set_a and not set_b:
            return 1.0
        intersection = len(set_a & set_b)
        union = len(set_a | set_b)
        return intersection / union if union > 0 else 0.0
