"""QA and cleansing engine for lead intelligence candidates."""
import re
from typing import Tuple


# Names that are fewer than 4 chars trigger the ambiguous flag
_MIN_CANDIDATE_NAME_CHARS = 4

# Generic/vague titles that should trigger ambiguous company flag
_GENERIC_TITLE_PATTERNS = [
    re.compile(r"^\s*director\s*$", re.IGNORECASE),
    re.compile(r"^\s*manager\s*$", re.IGNORECASE),
    re.compile(r"^\s*officer\s*$", re.IGNORECASE),
    re.compile(r"^\s*executive\s*$", re.IGNORECASE),
    re.compile(r"^\s*president\s*$", re.IGNORECASE),
    re.compile(r"^\s*principal\s*$", re.IGNORECASE),
    re.compile(r"^\s*partner\s*$", re.IGNORECASE),
    re.compile(r"^\s*associate\s*$", re.IGNORECASE),
    re.compile(r"^\s*analyst\s*$", re.IGNORECASE),
    re.compile(r"^\s*employee\s*$", re.IGNORECASE),
    re.compile(r"^\s*staff\s*$", re.IGNORECASE),
    re.compile(r"^\s*n/a\s*$", re.IGNORECASE),
    re.compile(r"^\s*unknown\s*$", re.IGNORECASE),
    re.compile(r"^\s*not\s+available\s*$", re.IGNORECASE),
]

# Tier labels
_TIER_1 = "Tier 1"
_TIER_2 = "Tier 2"
_TIER_3 = "Tier 3"
_TIER_4 = "Tier 4"

_AUTHORITATIVE_TIERS = {_TIER_1, _TIER_2}
_NEEDS_REVIEW_TIERS = {_TIER_3, _TIER_4}


class QAEngine:
    """Runs quality assurance checks and cleansing on a set of lead candidates.

    QA checks applied per candidate:
    1. name_valid: 2+ words, no numeric characters, length 3-80 chars.
    2. title_present: title field must not be empty.
    3. source_url_present: at least one URL must be present.
    4. snippet_present: extracted_text_span must not be empty.
    5. us_gate: group A firms with qa_us_gate_failed=True are moved to review_queue.
    6. ambiguous_company: short or generic person/title triggers flag, score capped at 69.
    7. needs_review: score 60-79 with Tier 3/4 or ambiguous_company flag.
    """

    def run_qa(self, candidates: list, firm_config: dict) -> Tuple[list, dict]:
        """Run all QA checks on a list of candidates.

        Args:
            candidates: List of candidate dicts, each already having relevance_score
                        and authority_tier populated by RelevanceScorer.
            firm_config: Firm configuration dict (used for group/target_type checks).

        Returns:
            Tuple of (final_candidates, qa_report_dict). final_candidates excludes
            those moved to review_queue. qa_report_dict contains summary statistics.
        """
        firm_group = (firm_config.get("group", "") or "").lower()
        total_raw = len(candidates)
        total_after_dedupe = total_raw  # deduplication is done before QA; this is the input count

        final: list = []
        review_queue: list = []
        excluded: list = []

        duplicates_merged_count = 0
        ambiguous_count = 0
        us_gate_failed_count = 0
        extraction_errors = 0
        source_urls_all: set = set()

        for cand in candidates:
            # Track merged records count
            merged_from = cand.get("merged_from", []) or []
            duplicates_merged_count += len(merged_from)

            # Collect all source URLs for reporting
            for url in (cand.get("source_urls", []) or []):
                if url:
                    source_urls_all.add(url)
            if cand.get("source_url"):
                source_urls_all.add(cand["source_url"])

            # --- Run individual checks ---
            qa_flags = self._run_checks(cand)

            # Apply exclusion: if fundamental checks fail, exclude entirely
            if not qa_flags["name_valid"] or not qa_flags["title_present"]:
                extraction_errors += 1
                cand["qa_flags"] = qa_flags
                cand["qa_excluded"] = True
                excluded.append(cand)
                continue

            # US gate check (group A only)
            if firm_group == "a" and cand.get("qa_us_gate_failed", False):
                us_gate_failed_count += 1
                cand["qa_flags"] = qa_flags
                cand["needs_review"] = True
                cand["review_reason"] = "us_gate_failed"
                review_queue.append(cand)
                continue

            # Ambiguous company/title check
            qa_ambiguous = qa_flags.get("ambiguous_company", False)
            if qa_ambiguous:
                ambiguous_count += 1
                # Cap score at 69
                if cand.get("relevance_score", 0) > 69:
                    cand["relevance_score"] = 69
                    if cand.get("score_breakdown"):
                        cand["score_breakdown"]["final_score"] = 69
                        cand["score_breakdown"]["ambiguous_cap_applied"] = True
                cand["qa_ambiguous_company"] = True

            # Needs review check
            needs_review = self._needs_review(cand, qa_flags)
            cand["needs_review"] = needs_review
            cand["qa_flags"] = qa_flags

            if needs_review:
                review_queue.append(cand)
            else:
                final.append(cand)

        # --- Build QA report ---
        all_people = final + review_queue
        authoritative_count = sum(
            1 for c in all_people
            if c.get("authority_tier", "") in _AUTHORITATIVE_TIERS
        )
        total_final = len(final)
        total_review = len(review_queue)
        total_counted = total_final + total_review

        authoritative_ratio = (
            authoritative_count / total_counted if total_counted > 0 else 0.0
        )

        contact_complete = sum(
            1 for c in final
            if c.get("email_inferred") is not None and c.get("email_inferred") != ""
        )
        contact_completeness = (
            contact_complete / total_final if total_final > 0 else 0.0
        )

        extraction_error_rate = (
            extraction_errors / total_raw if total_raw > 0 else 0.0
        )

        qa_report = {
            "duplicates_merged_count": duplicates_merged_count,
            "ambiguous_company_count": ambiguous_count,
            "us_gate_failed_count": us_gate_failed_count,
            "authoritative_ratio": round(authoritative_ratio, 4),
            "extraction_error_rate": round(extraction_error_rate, 4),
            "sources_fetched_count": len(source_urls_all),
            "total_raw_candidates": total_raw,
            "total_after_dedupe": total_after_dedupe,
            "total_final": total_final,
            "total_review_queue": total_review,
            "review_queue": review_queue,
            "excluded": excluded,
        }

        return final, qa_report

    # ------------------------------------------------------------------
    # Individual QA checks
    # ------------------------------------------------------------------

    def _run_checks(self, cand: dict) -> dict:
        """Run all individual QA checks on a single candidate.

        Args:
            cand: Candidate dict.

        Returns:
            Dict of check name -> bool (or additional metadata).
        """
        flags = {}

        # 1. name_valid
        flags["name_valid"] = self._check_name_valid(cand.get("name", "") or "")

        # 2. title_present
        flags["title_present"] = bool(
            (cand.get("title", "") or cand.get("title_normalized", "")).strip()
        )

        # 3. source_url_present
        source_urls = cand.get("source_urls", []) or []
        if isinstance(source_urls, str):
            source_urls = [source_urls]
        has_url = bool(source_urls) or bool(cand.get("source_url", ""))
        flags["source_url_present"] = has_url

        # 4. snippet_present
        flags["snippet_present"] = bool(
            (cand.get("extracted_text_span", "") or "").strip()
        )

        # 5. ambiguous_company: name too short or title too generic
        name = (cand.get("name_normalized", "") or cand.get("name", "")).strip()
        flags["ambiguous_company"] = self._check_ambiguous(name, cand.get("title", "") or "")

        return flags

    def _check_name_valid(self, name: str) -> bool:
        """Validate that a name has 2+ words, no digits, and reasonable length.

        Args:
            name: Raw or normalized name string.

        Returns:
            True if the name passes validation.
        """
        if not name:
            return False
        name = name.strip()
        # Length check
        if len(name) < 3 or len(name) > 80:
            return False
        # No numeric characters
        if re.search(r"\d", name):
            return False
        # Must have at least 2 words
        words = name.split()
        if len(words) < 2:
            return False
        return True

    def _check_ambiguous(self, name: str, title: str) -> bool:
        """Check for ambiguous company or person name signals.

        A candidate is considered ambiguous if:
        - The name is extremely short (< 4 characters), or
        - The title matches a generic/vague pattern.

        Args:
            name: Normalized person name.
            title: Job title string.

        Returns:
            True if the candidate is considered ambiguous.
        """
        # Very short name
        if name and len(name.replace(" ", "")) < _MIN_CANDIDATE_NAME_CHARS:
            return True

        # Generic title
        for pattern in _GENERIC_TITLE_PATTERNS:
            if pattern.match(title):
                return True

        return False

    def _needs_review(self, cand: dict, qa_flags: dict) -> bool:
        """Determine whether a candidate should go to the review queue.

        A candidate needs review if:
        - Score 60-79 AND authority_tier is Tier 3 or Tier 4, or
        - qa_ambiguous_company flag is True, or
        - Source URL or snippet is missing.

        Args:
            cand: Candidate dict (with relevance_score and authority_tier populated).
            qa_flags: Dict of QA flag results from _run_checks.

        Returns:
            True if the candidate should be moved to the review queue.
        """
        score = cand.get("relevance_score", 0) or 0
        tier = cand.get("authority_tier", "") or ""

        # Ambiguous flag always triggers review
        if qa_flags.get("ambiguous_company", False):
            return True

        # Missing source URL or snippet triggers review
        if not qa_flags.get("source_url_present", True):
            return True
        if not qa_flags.get("snippet_present", True):
            return True

        # Score range 60-79 with weak authority
        if 60 <= score <= 79 and tier in _NEEDS_REVIEW_TIERS:
            return True

        return False
