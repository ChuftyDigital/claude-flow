"""Relevance scoring module for lead intelligence candidates."""
from typing import Optional


# Source type groupings for authority scoring
TIER_1_SOURCES = {
    "sec_edgar_def14a",
    "sec_edgar_10k",
    "hkex_annual_report",
    "kosdaq_annual_report",
}

TIER_2_SOURCES = {
    "company_site_leadership",
    "company_site_board",
    "hkex_ir_site",
    "kosdaq_ir_site",
}

TIER_3_4_SOURCES = {
    "web_search_snippet",
    "linkedin",
}

# Keywords that boost score when found in bio/text
STRUCTURED_CREDIT_KEYWORDS = [
    "abs",
    "rmbs",
    "cmbs",
    "clo",
    "securitization",
    "securitisation",
    "mortgage",
    "asset-backed",
    "asset backed",
]

# Title patterns that grant positive title score
POSITIVE_TITLE_TERMS = [
    "structured credit",
    "securitized products",
    "securitised products",
    "abs",
    "rmbs",
    "cmbs",
    "mortgage",
    "asset-backed",
    "asset backed",
    "clo",
    "securitization",
    "securitisation",
]

SENIOR_TITLE_TERMS = [
    "portfolio manager",
    "pm",
    "managing director",
    "director",
    "head of",
    "chief",
    "president",
    "partner",
    "principal",
    "vice president",
    "svp",
    "evp",
    "md",
]

# Title patterns that trigger a negative score
NEGATIVE_TITLE_TERMS = [
    "human resources",
    " hr ",
    "recruiting",
    "recruitment",
    "marketing manager",
    "marketing coordinator",
    "marketing specialist",
    "marketing analyst",
    "marketing associate",
    "digital marketing",
    "social media",
    "administrative assistant",
    "receptionist",
    "it support",
    "helpdesk",
    "generic sales",
    "sales representative",
    "sales associate",
    "sales coordinator",
    "customer service",
    "customer success",
    "customer support",
]

# US location signals
US_LOCATION_SIGNALS = [
    "new york",
    "ny,",
    "new york,",
    " ny ",
    " usa",
    "united states",
    "u.s.",
    "u.s.a.",
    "connecticut",
    "greenwich",
    "stamford",
    "boston",
    "chicago",
    "los angeles",
    "san francisco",
    "dallas",
    "houston",
    "atlanta",
    "miami",
    "charlotte",
    "philadelphia",
    "washington dc",
    "washington, dc",
    "new jersey",
    "massachusetts",
    "california",
    "texas",
    "illinois",
    "florida",
]


class RelevanceScorer:
    """Scores lead candidates using a multi-component relevance formula.

    Score = TitleScore + KeywordScore + AuthorityScore + LocationScore + CrossValidationScore
    Maximum score is capped at 100.
    """

    def score_candidate(self, candidate: dict, firm_config: dict, all_sources: list) -> dict:
        """Score a single candidate against firm configuration and available sources.

        Args:
            candidate: Candidate dict with at minimum keys: title, bio_snippet or
                       extracted_text_span, source_type, name.
            firm_config: Firm configuration dict including target_type and group.
            all_sources: All source records for cross-validation.

        Returns:
            Dict with relevance_score, authority_tier, qa_us_gate_failed, and
            score_breakdown.
        """
        title = candidate.get("title", "") or ""
        title_normalized = candidate.get("title_normalized", title) or ""
        bio = (
            candidate.get("bio_snippet", "")
            or candidate.get("extracted_text_span", "")
            or ""
        )
        source_type = candidate.get("source_type", "") or ""
        firm_group = firm_config.get("group", "").lower()
        person_id = candidate.get("person_id", "")
        cross_validated = candidate.get("cross_validated", False)

        # --- Title Score ---
        title_score, title_reason = self._compute_title_score(title_normalized or title)

        # --- Keyword Score ---
        keyword_score, keyword_reason = self._compute_keyword_score(bio)

        # --- Authority Score ---
        authority_score, authority_reason = self._compute_authority_score(source_type)

        # --- Cross-validation Score ---
        cross_score = 0
        cross_reason = "single source"
        if cross_validated:
            cross_score = 10
            cross_reason = "cross-validated (+10)"

        # --- Location Score + US Gate ---
        location_score = 0
        qa_us_gate_failed = False
        location_reason = "N/A"

        if firm_group == "a":
            us_detected = self.detect_us_signal(candidate)
            if us_detected:
                location_score = 10
                location_reason = "US signal detected (+10)"
            else:
                location_reason = "Group A, no US signal — gate failed"
                qa_us_gate_failed = True

        # --- Compute raw total ---
        raw_score = title_score + keyword_score + authority_score + location_score + cross_score
        final_score = min(100, max(0, raw_score))

        # Apply US gate cap
        if qa_us_gate_failed:
            final_score = min(49, final_score)

        # --- Determine authority tier ---
        authority_tier = self.get_authority_tier(source_type, cross_validated)

        score_breakdown = {
            "title_score": title_score,
            "title_reason": title_reason,
            "keyword_score": keyword_score,
            "keyword_reason": keyword_reason,
            "authority_score": authority_score,
            "authority_reason": authority_reason,
            "location_score": location_score,
            "location_reason": location_reason,
            "cross_validation_score": cross_score,
            "cross_validation_reason": cross_reason,
            "raw_total": raw_score,
            "final_score": final_score,
        }

        return {
            "relevance_score": final_score,
            "authority_tier": authority_tier,
            "qa_us_gate_failed": qa_us_gate_failed,
            "score_breakdown": score_breakdown,
        }

    def _compute_title_score(self, title: str) -> tuple:
        """Compute the title component of the relevance score.

        Args:
            title: Job title string (normalized or raw).

        Returns:
            Tuple of (score int, reason str).
        """
        if not title:
            return 0, "no title"

        title_lower = title.lower()

        # Check for negative terms first
        for neg in NEGATIVE_TITLE_TERMS:
            if neg in title_lower:
                return -30, f"exclusion term '{neg}' in title (-30)"

        # Check for structured credit keyword in title
        has_structured = any(term in title_lower for term in POSITIVE_TITLE_TERMS)

        if not has_structured:
            return 0, "no structured credit keywords in title"

        # Base score for structured credit match
        base = 25

        # Check if also has a senior term (PM, MD, Director, etc.)
        has_senior = any(term in title_lower for term in SENIOR_TITLE_TERMS)

        if has_senior:
            score = base + 15
            return score, f"structured credit title with seniority (+{score})"

        return base, f"structured credit title match (+{base})"

    def _compute_keyword_score(self, bio: str) -> tuple:
        """Compute the keyword component from bio/text snippet.

        Each matching keyword adds +10, capped at +30 total.

        Args:
            bio: Bio snippet or extracted text span.

        Returns:
            Tuple of (score int, reason str).
        """
        if not bio:
            return 0, "no bio/snippet"

        bio_lower = bio.lower()
        matched = []
        for kw in STRUCTURED_CREDIT_KEYWORDS:
            if kw in bio_lower and kw not in matched:
                matched.append(kw)

        score = min(30, len(matched) * 10)
        if matched:
            return score, f"keywords matched: {matched} (+{score})"
        return 0, "no structured credit keywords in bio"

    def _compute_authority_score(self, source_type: str) -> tuple:
        """Compute the authority score based on source type.

        Args:
            source_type: The source type identifier string.

        Returns:
            Tuple of (score int, reason str).
        """
        if source_type in TIER_1_SOURCES:
            return 25, f"Tier 1 source '{source_type}' (+25)"
        if source_type in TIER_2_SOURCES:
            return 15, f"Tier 2 source '{source_type}' (+15)"
        if source_type in TIER_3_4_SOURCES:
            return 5, f"Tier 3/4 source '{source_type}' (+5)"
        return 0, f"unknown source type '{source_type}' (+0)"

    def get_authority_tier(self, source_type: str, cross_validated: bool = False) -> str:
        """Determine authority tier label from source type and cross-validation status.

        Args:
            source_type: The source type string.
            cross_validated: Whether the candidate appears in 2+ distinct source types.

        Returns:
            Authority tier string: 'Tier 1', 'Tier 2', 'Tier 3', or 'Tier 4'.
        """
        if source_type in TIER_1_SOURCES:
            return "Tier 1"
        if source_type in TIER_2_SOURCES:
            return "Tier 2"
        if cross_validated:
            return "Tier 3"
        return "Tier 4"

    def detect_us_signal(self, candidate: dict) -> bool:
        """Detect whether a candidate has a US location signal.

        Looks in location, bio_snippet, extracted_text_span, and source_urls fields.

        Args:
            candidate: The candidate record dict.

        Returns:
            True if a US location signal is detected, False otherwise.
        """
        search_fields = [
            candidate.get("location", "") or "",
            candidate.get("bio_snippet", "") or "",
            candidate.get("extracted_text_span", "") or "",
            candidate.get("address", "") or "",
            candidate.get("city", "") or "",
            candidate.get("state", "") or "",
            candidate.get("country", "") or "",
        ]

        # Also check source URLs for US-based domains/patterns
        source_urls = candidate.get("source_urls", []) or []
        if isinstance(source_urls, str):
            source_urls = [source_urls]
        for url in source_urls:
            search_fields.append(str(url))

        combined = " ".join(search_fields).lower()

        for signal in US_LOCATION_SIGNALS:
            if signal in combined:
                return True

        return False
