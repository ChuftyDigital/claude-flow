"""Benchmarking and run summary module for lead intelligence."""
import uuid
from datetime import datetime, timezone
from typing import Optional

# Role bucket constants
_BUCKET_STRUCTURED_CREDIT = "A_structured_credit"

# Authority tier constants for authoritative ratio computation
_AUTHORITATIVE_TIERS = {"Tier 1", "Tier 2"}

# High confidence threshold
_HIGH_CONFIDENCE_THRESHOLD = 70


def _utc_now() -> str:
    """Return the current UTC time as an ISO 8601 string.

    Returns:
        ISO timestamp string.
    """
    return datetime.now(timezone.utc).isoformat()


def _duration_seconds(start: str, end: str) -> float:
    """Compute elapsed time in seconds between two ISO timestamp strings.

    Args:
        start: ISO 8601 start timestamp string.
        end: ISO 8601 end timestamp string.

    Returns:
        Elapsed time in seconds as a float, or 0.0 if parsing fails.
    """
    try:
        fmt = "%Y-%m-%dT%H:%M:%S.%f+00:00"
        start_dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(end.replace("Z", "+00:00"))
        delta = end_dt - start_dt
        return round(delta.total_seconds(), 3)
    except Exception:
        return 0.0


class BenchmarkAnalyzer:
    """Generates run summary statistics for a lead intelligence pipeline execution.

    Produces a structured run_summary.json-compatible dict containing
    metrics about the full pipeline run: firms processed, sources fetched,
    candidate counts, authority distribution, and QA report embedding.
    """

    def generate_run_summary(
        self,
        people: list,
        firms: list,
        sources: list,
        qa_report: dict,
        run_start: str,
        run_end: str,
        mode: str = "safe",
    ) -> dict:
        """Generate a complete run summary dict for a pipeline execution.

        Args:
            people: Final list of qualified candidate dicts (after QA, excluding
                    review queue).
            firms: List of firm configuration/metadata dicts processed in this run.
            sources: List of source fetch record dicts (one per URL attempted).
            qa_report: QA report dict as produced by QAEngine.run_qa.
            run_start: ISO 8601 UTC timestamp when the run started.
            run_end: ISO 8601 UTC timestamp when the run ended.
            mode: Pipeline mode — 'safe' or 'api'. Defaults to 'safe'.

        Returns:
            Run summary dict compatible with run_summary.json output.
        """
        run_id = str(uuid.uuid4())

        total_firms = len(firms)
        total_sources_fetched = len(sources)
        total_raw_candidates = qa_report.get("total_raw_candidates", 0)
        total_after_dedupe = qa_report.get("total_after_dedupe", 0)
        total_final_people = qa_report.get("total_final", len(people))
        total_review_queue = qa_report.get("total_review_queue", 0)
        duration = _duration_seconds(run_start, run_end)

        # Group/target type counts
        group_a_count = sum(
            1 for f in firms
            if (f.get("group", "") or "").lower() == "a"
        )
        group_b_count = sum(
            1 for f in firms
            if (f.get("group", "") or "").lower() == "b"
        )

        # High confidence count (score >= 70)
        high_confidence_count = sum(
            1 for p in people
            if (p.get("relevance_score", 0) or 0) >= _HIGH_CONFIDENCE_THRESHOLD
        )

        # Authoritative ratio
        authoritative_count = sum(
            1 for p in people
            if p.get("authority_tier", "") in _AUTHORITATIVE_TIERS
        )
        authoritative_ratio = (
            round(authoritative_count / len(people), 4) if people else 0.0
        )

        # Firms with at least one structured credit candidate
        firms_with_sc_ids: set = set()
        for p in people:
            if p.get("role_bucket") == _BUCKET_STRUCTURED_CREDIT:
                fid = p.get("firm_id", "")
                if fid:
                    firms_with_sc_ids.add(fid)
        firms_with_structured_credit = len(firms_with_sc_ids)

        # Contact completeness ratio
        with_email = sum(
            1 for p in people
            if p.get("email_inferred") is not None and p.get("email_inferred") != ""
        )
        contact_completeness_ratio = (
            round(with_email / len(people), 4) if people else 0.0
        )

        # Sources by type breakdown
        sources_by_type: dict = {}
        for src in sources:
            st = src.get("source_type", "unknown") or "unknown"
            sources_by_type[st] = sources_by_type.get(st, 0) + 1

        # QA report embedding (clean copy without internal lists)
        embedded_qa = {
            k: v
            for k, v in qa_report.items()
            if k not in ("review_queue", "excluded")
        }

        summary = {
            "run_id": run_id,
            "run_start": run_start,
            "run_end": run_end,
            "duration_seconds": duration,
            "mode": mode,
            "total_firms": total_firms,
            "group_a_count": group_a_count,
            "group_b_count": group_b_count,
            "total_sources_fetched": total_sources_fetched,
            "total_raw_candidates": total_raw_candidates,
            "total_after_dedupe": total_after_dedupe,
            "total_final_people": total_final_people,
            "total_review_queue": total_review_queue,
            "high_confidence_count": high_confidence_count,
            "authoritative_ratio": authoritative_ratio,
            "firms_with_structured_credit": firms_with_structured_credit,
            "contact_completeness_ratio": contact_completeness_ratio,
            "sources_by_type": sources_by_type,
            "qa_report": embedded_qa,
        }

        return summary

    def format_summary_text(self, summary: dict) -> str:
        """Format a run summary dict as a human-readable text report.

        Args:
            summary: Run summary dict as produced by generate_run_summary.

        Returns:
            Multi-line text string suitable for logging or console output.
        """
        lines = [
            "=" * 60,
            "ALTUVA LEAD INTELLIGENCE ENGINE — RUN SUMMARY",
            "=" * 60,
            f"Run ID:            {summary.get('run_id', 'N/A')}",
            f"Mode:              {summary.get('mode', 'safe').upper()}",
            f"Started:           {summary.get('run_start', 'N/A')}",
            f"Ended:             {summary.get('run_end', 'N/A')}",
            f"Duration:          {summary.get('duration_seconds', 0):.1f}s",
            "",
            "FIRMS",
            f"  Total firms:     {summary.get('total_firms', 0)}",
            f"  Group A:         {summary.get('group_a_count', 0)}",
            f"  Group B:         {summary.get('group_b_count', 0)}",
            f"  With Structured Credit: {summary.get('firms_with_structured_credit', 0)}",
            "",
            "SOURCES",
            f"  Fetched:         {summary.get('total_sources_fetched', 0)}",
        ]

        sources_by_type = summary.get("sources_by_type", {})
        for st, count in sorted(sources_by_type.items(), key=lambda x: -x[1]):
            lines.append(f"    {st}: {count}")

        lines += [
            "",
            "CANDIDATES",
            f"  Raw:             {summary.get('total_raw_candidates', 0)}",
            f"  After dedupe:    {summary.get('total_after_dedupe', 0)}",
            f"  Final:           {summary.get('total_final_people', 0)}",
            f"  Review queue:    {summary.get('total_review_queue', 0)}",
            f"  High confidence: {summary.get('high_confidence_count', 0)}",
            "",
            "QUALITY",
            f"  Authoritative:   {summary.get('authoritative_ratio', 0.0):.1%}",
            f"  Contact emails:  {summary.get('contact_completeness_ratio', 0.0):.1%}",
            "=" * 60,
        ]

        qa = summary.get("qa_report", {})
        if qa:
            lines += [
                "QA REPORT",
                f"  Duplicates merged:   {qa.get('duplicates_merged_count', 0)}",
                f"  US gate failed:      {qa.get('us_gate_failed_count', 0)}",
                f"  Ambiguous company:   {qa.get('ambiguous_company_count', 0)}",
                f"  Extraction errors:   {qa.get('extraction_error_rate', 0.0):.1%}",
                "=" * 60,
            ]

        return "\n".join(lines)

    def compute_source_hit_rate(self, sources: list) -> dict:
        """Compute per-source-type fetch and parse success rates.

        Args:
            sources: List of source fetch record dicts.

        Returns:
            Dict keyed by source_type with fetch_count and parse_success_rate.
        """
        stats: dict = {}

        for src in sources:
            st = src.get("source_type", "unknown") or "unknown"
            if st not in stats:
                stats[st] = {"fetch_count": 0, "success_count": 0}
            stats[st]["fetch_count"] += 1
            success = src.get("parse_success", src.get("success", False))
            if success:
                stats[st]["success_count"] += 1

        result = {}
        for st, s in stats.items():
            total = s["fetch_count"]
            result[st] = {
                "fetch_count": total,
                "parse_success_rate": (
                    round(s["success_count"] / total, 4) if total > 0 else 0.0
                ),
            }

        return result
