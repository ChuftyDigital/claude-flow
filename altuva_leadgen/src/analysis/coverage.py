"""Coverage analysis module for lead intelligence."""
from typing import Optional

# Role bucket constants
_BUCKET_BOARD = "B_board"
_BUCKET_C_SUITE = "B_c_suite"
_BUCKET_STRUCTURED_CREDIT = "A_structured_credit"
_BUCKET_PARTNER_OWNER = "B_partner_owner"

# High confidence score threshold
_HIGH_CONFIDENCE_THRESHOLD = 70

# Authoritative tier labels
_AUTHORITATIVE_TIERS = {"Tier 1", "Tier 2"}


class CoverageAnalyzer:
    """Analyzes how well each firm is covered across extracted people and sources.

    Produces per-firm coverage rows and a source matrix showing fetch success
    rates by firm and source type.
    """

    def analyze(self, people: list, firms: list, sources: list) -> list:
        """Produce firm-level coverage metrics from extracted people and sources.

        For each firm, computes board count, executive count, structured credit
        presence, confidence distribution, authority ratio, and contact completeness.

        Args:
            people: List of deduplicated, QA-passed candidate dicts.
            firms: List of firm configuration/metadata dicts.
            sources: List of source fetch record dicts (one per URL/source_type
                     attempt, with keys: firm_id, source_type, success, etc.)

        Returns:
            List of firm_coverage dicts, one per firm.
        """
        # Build firm lookup index
        firm_index: dict = {}
        for firm in firms:
            fid = firm.get("firm_id", "") or firm.get("id", "")
            if fid:
                firm_index[fid] = firm

        # Group people by firm_id
        people_by_firm: dict = {}
        for person in people:
            fid = person.get("firm_id", "__unknown__")
            people_by_firm.setdefault(fid, []).append(person)

        # Build source success stats by firm
        source_stats_by_firm: dict = {}
        for src in sources:
            fid = src.get("firm_id", "__unknown__")
            source_stats_by_firm.setdefault(fid, []).append(src)

        coverage_rows = []

        for firm in firms:
            fid = firm.get("firm_id", "") or firm.get("id", "")
            firm_people = people_by_firm.get(fid, [])
            firm_sources = source_stats_by_firm.get(fid, [])

            row = self._compute_firm_coverage(firm, firm_people, firm_sources)
            coverage_rows.append(row)

        return coverage_rows

    def build_source_matrix(self, sources: list) -> list:
        """Build a per-firm per-source-type matrix from source fetch records.

        Each row represents one (firm, source_type) combination, with counts
        of how many sources were fetched and the parse success rate.

        Args:
            sources: List of source fetch record dicts. Each record should have
                     at minimum: firm_id, firm_normalized, source_type, and a
                     success (bool) or parse_success (bool) field.

        Returns:
            List of dicts, each with firm_normalized, source_type,
            count_fetched, and parse_success_rate.
        """
        # Aggregate by (firm_id, source_type)
        matrix: dict = {}

        for src in sources:
            fid = src.get("firm_id", "__unknown__")
            source_type = src.get("source_type", "unknown")
            key = (fid, source_type)

            if key not in matrix:
                matrix[key] = {
                    "firm_id": fid,
                    "firm_normalized": src.get("firm_normalized", ""),
                    "source_type": source_type,
                    "count_fetched": 0,
                    "count_success": 0,
                }

            matrix[key]["count_fetched"] += 1
            # Accept either 'success' or 'parse_success' as the success indicator
            success = src.get("parse_success", src.get("success", False))
            if success:
                matrix[key]["count_success"] += 1

        # Compute parse_success_rate
        rows = []
        for entry in matrix.values():
            count = entry["count_fetched"]
            successes = entry["count_success"]
            entry["parse_success_rate"] = round(successes / count, 4) if count > 0 else 0.0
            # Remove internal count_success from output
            output_row = {k: v for k, v in entry.items() if k != "count_success"}
            rows.append(output_row)

        # Sort by firm_normalized, then source_type
        rows.sort(key=lambda r: (r.get("firm_normalized", ""), r.get("source_type", "")))

        return rows

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _compute_firm_coverage(self, firm: dict, people: list, sources: list) -> dict:
        """Compute coverage metrics for a single firm.

        Args:
            firm: Firm configuration/metadata dict.
            people: List of candidate dicts for this firm.
            sources: List of source fetch records for this firm.

        Returns:
            Firm coverage dict with all metrics.
        """
        firm_normalized = firm.get("firm_normalized", firm.get("name", ""))
        target_type = firm.get("target_type", "")

        # Role bucket counts
        board_people = [p for p in people if p.get("role_bucket") == _BUCKET_BOARD]
        exec_people = [p for p in people if p.get("role_bucket") == _BUCKET_C_SUITE]
        sc_people = [p for p in people if p.get("role_bucket") == _BUCKET_STRUCTURED_CREDIT]

        extracted_board_count = len(board_people)
        exec_count = len(exec_people)
        structured_credit_found = len(sc_people) > 0

        # Official board count from firm config if available
        official_board_count: Optional[int] = firm.get("official_board_count", None)
        if isinstance(official_board_count, str):
            try:
                official_board_count = int(official_board_count)
            except (ValueError, TypeError):
                official_board_count = None

        # Board coverage ratio
        board_coverage_ratio: Optional[float] = None
        if official_board_count and official_board_count > 0:
            board_coverage_ratio = round(
                extracted_board_count / official_board_count, 4
            )

        # High confidence count
        high_confidence_count = sum(
            1 for p in people
            if (p.get("relevance_score", 0) or 0) >= _HIGH_CONFIDENCE_THRESHOLD
        )

        # Authoritative ratio (Tier 1 + Tier 2)
        authoritative_count = sum(
            1 for p in people
            if p.get("authority_tier", "") in _AUTHORITATIVE_TIERS
        )
        authoritative_ratio = (
            round(authoritative_count / len(people), 4) if people else 0.0
        )

        # Contact completeness ratio
        with_email = sum(
            1 for p in people
            if p.get("email_inferred") is not None and p.get("email_inferred") != ""
        )
        contact_completeness_ratio = (
            round(with_email / len(people), 4) if people else 0.0
        )

        return {
            "firm_id": firm.get("firm_id", firm.get("id", "")),
            "firm_normalized": firm_normalized,
            "target_type": target_type,
            "official_board_count": official_board_count,
            "extracted_board_count": extracted_board_count,
            "board_coverage_ratio": board_coverage_ratio,
            "exec_count": exec_count,
            "structured_credit_found": structured_credit_found,
            "structured_credit_count": len(sc_people),
            "total_people_extracted": len(people),
            "high_confidence_count": high_confidence_count,
            "authoritative_ratio": authoritative_ratio,
            "contact_completeness_ratio": contact_completeness_ratio,
        }
