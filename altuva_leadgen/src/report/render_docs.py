"""
Report rendering module for Altuva Lead Intelligence Engine.

Handles:
- Run log summary appending
- Data quality report JSON output
- Run summary JSON output
- DELIVERY_SUMMARY.md updates
"""

import json
import os
from datetime import datetime, timezone
from typing import Any


class ReportRenderer:
    """Renders and writes all output reports for a pipeline run."""

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def render_run_log_summary(self, run_summary: dict, log_path: str) -> None:
        """Append a human-readable summary block to run.log.

        Args:
            run_summary: The run_summary dict produced by BenchmarkAnalyzer.
            log_path: Absolute or relative path to run.log.
        """
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)

        lines = []
        lines.append("=" * 72)
        lines.append(f"RUN SUMMARY  {self._now_iso()}")
        lines.append("=" * 72)
        lines.append(f"  run_id             : {run_summary.get('run_id', 'N/A')}")
        lines.append(f"  mode               : {run_summary.get('mode', 'N/A')}")
        lines.append(f"  firms_requested    : {run_summary.get('firms_requested', 0)}")
        lines.append(f"  firms_processed    : {run_summary.get('firms_processed', 0)}")
        lines.append(f"  firms_with_results : {run_summary.get('firms_with_results', 0)}")
        lines.append(f"  total_candidates   : {run_summary.get('total_candidates_raw', 0)}")
        lines.append(f"  total_final        : {run_summary.get('total_candidates_final', 0)}")
        lines.append(f"  sources_fetched    : {run_summary.get('sources_fetched', 0)}")
        lines.append(f"  sources_failed     : {run_summary.get('sources_failed', 0)}")
        lines.append(f"  emails_inferred    : {run_summary.get('emails_inferred', 0)}")
        lines.append(f"  enrichment_hits    : {run_summary.get('enrichment_hits', 0)}")
        lines.append(f"  review_queue_count : {run_summary.get('review_queue_count', 0)}")
        lines.append(f"  elapsed_seconds    : {run_summary.get('elapsed_seconds', 0):.1f}")

        qa = run_summary.get("qa_summary", {})
        if qa:
            lines.append("")
            lines.append("  QA Summary:")
            lines.append(f"    us_gate_failed     : {qa.get('us_gate_failed', 0)}")
            lines.append(f"    ambiguous_company  : {qa.get('ambiguous_company', 0)}")
            lines.append(f"    duplicates_removed : {qa.get('duplicates_removed', 0)}")
            lines.append(f"    low_score_removed  : {qa.get('low_score_removed', 0)}")

        per_firm = run_summary.get("per_firm", {})
        if per_firm:
            lines.append("")
            lines.append("  Per-Firm Results:")
            for firm_id, stats in sorted(per_firm.items()):
                name = stats.get("firm_normalized", firm_id)
                final = stats.get("candidates_final", 0)
                raw = stats.get("candidates_raw", 0)
                srcs = stats.get("sources_fetched", 0)
                lines.append(f"    {name:<35} raw={raw:>4}  final={final:>4}  sources={srcs:>3}")

        lines.append("=" * 72)
        lines.append("")

        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    # ------------------------------------------------------------------

    def render_data_quality_report(self, qa_report: dict, output_path: str) -> None:
        """Write data_quality_report.json with pretty formatting.

        Args:
            qa_report: QA report dict from QAEngine.run_qa().
            output_path: Path to write data_quality_report.json.
        """
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        report = {
            "generated_at": self._now_iso(),
            "report_version": "1.0",
            **qa_report,
        }

        with open(output_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False, default=self._json_default)

    # ------------------------------------------------------------------

    def render_run_summary(self, run_summary: dict, output_path: str) -> None:
        """Write run_summary.json.

        Args:
            run_summary: The run_summary dict.
            output_path: Path to write run_summary.json.
        """
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        with open(output_path, "w", encoding="utf-8") as fh:
            json.dump(run_summary, fh, indent=2, ensure_ascii=False, default=self._json_default)

    # ------------------------------------------------------------------

    def update_delivery_docs(self, run_summary: dict, docs_dir: str) -> None:
        """Update DELIVERY_SUMMARY.md by appending a 'Latest Run Stats' section.

        If the file does not exist, it is created from scratch.

        Args:
            run_summary: The run_summary dict.
            docs_dir: Directory containing DELIVERY_SUMMARY.md.
        """
        os.makedirs(docs_dir, exist_ok=True)
        md_path = os.path.join(docs_dir, "DELIVERY_SUMMARY.md")

        existing_content = ""
        if os.path.exists(md_path):
            with open(md_path, "r", encoding="utf-8") as fh:
                existing_content = fh.read()

        # Strip any prior "Latest Run Stats" section so we replace it cleanly
        marker = "\n## Latest Run Stats"
        if marker in existing_content:
            existing_content = existing_content[: existing_content.index(marker)]

        stats_section = self._build_latest_run_stats_section(run_summary)

        with open(md_path, "w", encoding="utf-8") as fh:
            if existing_content.strip():
                fh.write(existing_content.rstrip() + "\n")
            else:
                # Create a minimal header when the file is brand new
                fh.write("# Altuva Lead Intelligence Engine — Delivery Summary\n")
                fh.write("\nThis file is auto-maintained by the pipeline.\n")
            fh.write(stats_section)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _build_latest_run_stats_section(self, run_summary: dict) -> str:
        """Build the markdown block for the latest run stats."""
        run_id = run_summary.get("run_id", "N/A")
        mode = run_summary.get("mode", "N/A")
        ts = run_summary.get("run_timestamp", self._now_iso())
        elapsed = run_summary.get("elapsed_seconds", 0)
        firms_requested = run_summary.get("firms_requested", 0)
        firms_processed = run_summary.get("firms_processed", 0)
        firms_with_results = run_summary.get("firms_with_results", 0)
        total_raw = run_summary.get("total_candidates_raw", 0)
        total_final = run_summary.get("total_candidates_final", 0)
        sources_fetched = run_summary.get("sources_fetched", 0)
        sources_failed = run_summary.get("sources_failed", 0)
        emails_inferred = run_summary.get("emails_inferred", 0)
        enrichment_hits = run_summary.get("enrichment_hits", 0)
        review_queue = run_summary.get("review_queue_count", 0)

        qa = run_summary.get("qa_summary", {})
        us_gate = qa.get("us_gate_failed", 0)
        ambiguous = qa.get("ambiguous_company", 0)
        dupes = qa.get("duplicates_removed", 0)
        low_score = qa.get("low_score_removed", 0)

        lines = [
            "",
            "## Latest Run Stats",
            "",
            f"| Field | Value |",
            f"|---|---|",
            f"| Run ID | `{run_id}` |",
            f"| Timestamp | {ts} |",
            f"| Mode | {mode} |",
            f"| Elapsed | {elapsed:.1f}s |",
            f"| Firms Requested | {firms_requested} |",
            f"| Firms Processed | {firms_processed} |",
            f"| Firms With Results | {firms_with_results} |",
            f"| Candidates (Raw) | {total_raw} |",
            f"| Candidates (Final) | {total_final} |",
            f"| Sources Fetched | {sources_fetched} |",
            f"| Sources Failed | {sources_failed} |",
            f"| Emails Inferred | {emails_inferred} |",
            f"| Enrichment Hits | {enrichment_hits} |",
            f"| Review Queue | {review_queue} |",
            "",
            "### QA Removals",
            "",
            f"| Reason | Count |",
            f"|---|---|",
            f"| US Gate Failed | {us_gate} |",
            f"| Ambiguous Company | {ambiguous} |",
            f"| Duplicates Removed | {dupes} |",
            f"| Low Score Removed | {low_score} |",
            "",
        ]

        per_firm = run_summary.get("per_firm", {})
        if per_firm:
            lines.append("### Per-Firm Coverage")
            lines.append("")
            lines.append("| Firm | Raw | Final | Sources |")
            lines.append("|---|---|---|---|")
            for firm_id, stats in sorted(per_firm.items()):
                name = stats.get("firm_normalized", firm_id)
                final = stats.get("candidates_final", 0)
                raw = stats.get("candidates_raw", 0)
                srcs = stats.get("sources_fetched", 0)
                lines.append(f"| {name} | {raw} | {final} | {srcs} |")
            lines.append("")

        return "\n".join(lines)

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _json_default(obj: Any) -> Any:
        """JSON serialization fallback for non-standard types."""
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        return str(obj)
