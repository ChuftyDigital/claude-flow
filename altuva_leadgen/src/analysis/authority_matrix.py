"""Authority matrix builder for lead intelligence analysis."""


# Source authority ranking definitions — in descending order of authority.
# Each entry: (source_type, tier, rank, description, expected_accuracy)
_SOURCE_AUTHORITY_TABLE = [
    {
        "rank": 1,
        "source_type": "sec_edgar_def14a",
        "tier": "Tier 1",
        "description": "Proxy statement, highest authority, board confirmed",
        "expected_accuracy": 0.98,
    },
    {
        "rank": 2,
        "source_type": "sec_edgar_10k",
        "tier": "Tier 1",
        "description": "Annual report, officers confirmed",
        "expected_accuracy": 0.97,
    },
    {
        "rank": 3,
        "source_type": "hkex_annual_report",
        "tier": "Tier 1",
        "description": "HKEX annual report, board confirmed",
        "expected_accuracy": 0.96,
    },
    {
        "rank": 4,
        "source_type": "kosdaq_annual_report",
        "tier": "Tier 1",
        "description": "Korean annual report, board confirmed",
        "expected_accuracy": 0.95,
    },
    {
        "rank": 5,
        "source_type": "company_site_leadership",
        "tier": "Tier 2",
        "description": "Official company leadership page",
        "expected_accuracy": 0.88,
    },
    {
        "rank": 6,
        "source_type": "company_site_board",
        "tier": "Tier 2",
        "description": "Official board page",
        "expected_accuracy": 0.87,
    },
    {
        "rank": 7,
        "source_type": "hkex_ir_site",
        "tier": "Tier 2",
        "description": "HKEX IR site",
        "expected_accuracy": 0.85,
    },
    {
        "rank": 8,
        "source_type": "kosdaq_ir_site",
        "tier": "Tier 2",
        "description": "KOSDAQ IR site",
        "expected_accuracy": 0.83,
    },
    {
        "rank": 9,
        "source_type": "web_search_snippet",
        "tier": "Tier 3",
        "description": "Reputable media / general web",
        "expected_accuracy": 0.65,
    },
    {
        "rank": 10,
        "source_type": "linkedin",
        "tier": "Tier 4",
        "description": "LinkedIn only, unverified",
        "expected_accuracy": 0.55,
    },
]

# Build a lookup dict for O(1) tier lookup
_SOURCE_TYPE_TO_TIER = {entry["source_type"]: entry["tier"] for entry in _SOURCE_AUTHORITY_TABLE}

# Role bucket labels
_ALL_ROLE_BUCKETS = [
    "A_structured_credit",
    "B_board",
    "B_c_suite",
    "B_partner_owner",
    "unknown",
]

# All tier labels in display order
_ALL_TIERS = ["Tier 1", "Tier 2", "Tier 3", "Tier 4"]


class AuthorityMatrix:
    """Builds authority breakdown matrices from a set of lead candidates.

    The authority matrix shows how candidates are distributed across source
    types, authority tiers, and role buckets — both globally and per firm.
    """

    def build_matrix(self, people: list) -> dict:
        """Build a cross-firm authority breakdown matrix.

        Computes:
        - Global counts per tier
        - Global counts per source_type
        - Global counts per role_bucket
        - Per-firm breakdown by tier and source_type
        - Source type contribution map (source_type -> count)

        Args:
            people: List of candidate dicts, each with authority_tier,
                    source_type, role_bucket, and firm_id fields.

        Returns:
            Dict with keys: global_by_tier, global_by_source_type,
            global_by_role_bucket, per_firm, source_contribution.
        """
        # --- Global tier counts ---
        global_by_tier: dict = {tier: 0 for tier in _ALL_TIERS}

        # --- Global source_type counts ---
        global_by_source_type: dict = {}

        # --- Global role_bucket counts ---
        global_by_role_bucket: dict = {bucket: 0 for bucket in _ALL_ROLE_BUCKETS}

        # --- Per-firm breakdown ---
        per_firm: dict = {}

        for person in people:
            tier = person.get("authority_tier", "Tier 4") or "Tier 4"
            source_type = person.get("source_type", "unknown") or "unknown"
            role_bucket = person.get("role_bucket", "unknown") or "unknown"
            firm_id = person.get("firm_id", "__unknown__") or "__unknown__"
            firm_normalized = person.get("firm_normalized", firm_id)

            # Update global tier
            if tier in global_by_tier:
                global_by_tier[tier] += 1
            else:
                global_by_tier[tier] = 1

            # Update global source_type
            global_by_source_type[source_type] = global_by_source_type.get(source_type, 0) + 1

            # Update global role_bucket
            if role_bucket in global_by_role_bucket:
                global_by_role_bucket[role_bucket] += 1
            else:
                global_by_role_bucket[role_bucket] = 1

            # Update per_firm
            if firm_id not in per_firm:
                per_firm[firm_id] = {
                    "firm_id": firm_id,
                    "firm_normalized": firm_normalized,
                    "total": 0,
                    "by_tier": {t: 0 for t in _ALL_TIERS},
                    "by_source_type": {},
                    "by_role_bucket": {b: 0 for b in _ALL_ROLE_BUCKETS},
                }

            firm_entry = per_firm[firm_id]
            firm_entry["total"] += 1

            if tier in firm_entry["by_tier"]:
                firm_entry["by_tier"][tier] += 1
            else:
                firm_entry["by_tier"][tier] = 1

            firm_entry["by_source_type"][source_type] = (
                firm_entry["by_source_type"].get(source_type, 0) + 1
            )

            if role_bucket in firm_entry["by_role_bucket"]:
                firm_entry["by_role_bucket"][role_bucket] += 1
            else:
                firm_entry["by_role_bucket"][role_bucket] = 1

        # Compute per-firm authoritative_ratio (Tier 1 + Tier 2)
        for firm_entry in per_firm.values():
            total = firm_entry["total"]
            auth_count = firm_entry["by_tier"].get("Tier 1", 0) + firm_entry["by_tier"].get("Tier 2", 0)
            firm_entry["authoritative_ratio"] = (
                round(auth_count / total, 4) if total > 0 else 0.0
            )

        # Source contribution: sorted descending by count
        source_contribution = sorted(
            [
                {"source_type": st, "count": cnt}
                for st, cnt in global_by_source_type.items()
            ],
            key=lambda x: x["count"],
            reverse=True,
        )

        # Global totals summary
        total_people = len(people)
        tier_1_2_count = global_by_tier.get("Tier 1", 0) + global_by_tier.get("Tier 2", 0)
        global_authoritative_ratio = (
            round(tier_1_2_count / total_people, 4) if total_people > 0 else 0.0
        )

        return {
            "total_people": total_people,
            "global_authoritative_ratio": global_authoritative_ratio,
            "global_by_tier": global_by_tier,
            "global_by_source_type": global_by_source_type,
            "global_by_role_bucket": global_by_role_bucket,
            "per_firm": list(per_firm.values()),
            "source_contribution": source_contribution,
        }

    def source_authority_ranking(self) -> list:
        """Return an ordered list of source types with authority rank and metadata.

        Returns sources in ascending rank order (rank 1 = most authoritative).

        Returns:
            List of dicts, each with: rank, source_type, tier, description,
            expected_accuracy.
        """
        return [dict(entry) for entry in _SOURCE_AUTHORITY_TABLE]

    def get_tier_for_source(self, source_type: str) -> str:
        """Return the authority tier for a given source type.

        Args:
            source_type: The source type identifier string.

        Returns:
            Tier string ('Tier 1', 'Tier 2', 'Tier 3', 'Tier 4') or
            'Tier 4' as default for unknown source types.
        """
        return _SOURCE_TYPE_TO_TIER.get(source_type, "Tier 4")

    def summary_table(self, people: list) -> list:
        """Produce a flat summary table of counts by tier and source type.

        Useful for generating report tables showing how many candidates came
        from each source type, grouped by authority tier.

        Args:
            people: List of candidate dicts.

        Returns:
            List of dicts with tier, source_type, count, percentage columns.
        """
        total = len(people)
        counts: dict = {}

        for person in people:
            tier = person.get("authority_tier", "Tier 4") or "Tier 4"
            source_type = person.get("source_type", "unknown") or "unknown"
            key = (tier, source_type)
            counts[key] = counts.get(key, 0) + 1

        rows = []
        for entry in _SOURCE_AUTHORITY_TABLE:
            tier = entry["tier"]
            st = entry["source_type"]
            key = (tier, st)
            count = counts.get(key, 0)
            rows.append({
                "rank": entry["rank"],
                "tier": tier,
                "source_type": st,
                "description": entry["description"],
                "count": count,
                "percentage": round(count / total * 100, 2) if total > 0 else 0.0,
            })

        # Include any unknown source types not in the ranking table
        known_source_types = {entry["source_type"] for entry in _SOURCE_AUTHORITY_TABLE}
        for (tier, st), count in counts.items():
            if st not in known_source_types:
                rows.append({
                    "rank": 99,
                    "tier": tier,
                    "source_type": st,
                    "description": "Unclassified source",
                    "count": count,
                    "percentage": round(count / total * 100, 2) if total > 0 else 0.0,
                })

        rows.sort(key=lambda r: (r["rank"], r["source_type"]))
        return rows
