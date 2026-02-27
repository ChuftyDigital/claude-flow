# Methodology

## Pipeline Architecture

The pipeline operates as a sequential, multi-stage ETL with an append-only audit log. Each stage is independently testable and produces structured intermediate artifacts.

```mermaid
flowchart TD
    A[Input: input_firms.csv] --> B[Stage 0: Entity Resolution]
    B --> C[Stage 1: Raw Evidence Capture]
    C --> D1[SEC EDGAR DEF 14A / 10-K]
    C --> D2[HKEX Annual Reports]
    C --> D3[KOSDAQ / DART Reports]
    C --> D4[Company Site Crawler]
    C --> D5[Web Search DuckDuckGo]
    D1 & D2 & D3 & D4 & D5 --> E[raw_candidates.jsonl append-only]
    E --> F[Stage 2: Person Extraction]
    F --> G[Stage 3: Scoring + Role Taxonomy]
    G --> H{US Gate Check}
    H -->|Group A + No US Signal| I[Flag: qa_us_gate_failed]
    H -->|Pass| J[Stage 4: QA + Deduplication]
    I --> J
    J --> K[Stage 5: Contact Enrichment]
    K --> L[Stage 6: Output Generation]
    L --> M[Stage 7: Coverage + Benchmark Analysis]
    M --> N[people.csv + all normalized tables]
    M --> O[firm_coverage_analysis.csv]
    M --> P[data_quality_report.json]
```

### Stage Descriptions

| Stage | Name | Input | Output | Key Operations |
|-------|------|-------|--------|----------------|
| 0 | Entity Resolution | `input_firms.csv` | Enriched firm records | Domain validation, CIK lookup, exchange normalization |
| 1 | Raw Evidence Capture | Firm records | `raw_sources.csv`, fetched HTML/PDF | Multi-source fetch with rate limiting and caching |
| 2 | Person Extraction | Fetched documents | `raw_candidates.jsonl` | NLP name/title extraction, regex matching |
| 3 | Scoring + Taxonomy | Raw candidates | Scored candidates | Title scoring, keyword signals, authority score, location gate |
| 4 | QA + Deduplication | Scored candidates | Deduped, QA-flagged candidates | RapidFuzz dedup, US gate, review queue population |
| 5 | Contact Enrichment | QA-passed candidates | Candidates with contact fields | Email inference, LinkedIn resolution (api mode), phone lookup |
| 6 | Output Generation | Enriched candidates | All output files | CSV/JSONL write, normalized table splits |
| 7 | Coverage + Benchmark | Output files | `firm_coverage_analysis.csv`, `data_quality_report.json` | Per-firm metrics, QA thresholds, benchmark comparison |

---

## Source Authority Ranking

Sources are ranked by expected accuracy and regulatory authority. The authority tier directly contributes to the scoring model.

| Tier | Source Type | Source ID | Description | Expected Title Accuracy | Expected Name Accuracy |
|------|-------------|-----------|-------------|------------------------|----------------------|
| Tier 1 | SEC EDGAR DEF 14A | `edgar_def14a` | SEC proxy statement — legally required disclosure of all directors and named executives | 98% | 99% |
| Tier 1 | SEC EDGAR 10-K | `edgar_10k` | Annual report — named executive officers section | 95% | 99% |
| Tier 1 | HKEX Annual Report | `hkex_annual` | Hong Kong Stock Exchange annual report — directors and senior management section | 94% | 97% |
| Tier 1 | KOSDAQ / DART Disclosure | `dart_disclosure` | Korea Financial Supervisory Service electronic disclosure | 93% | 97% |
| Tier 2 | Company Website — Leadership Page | `company_site_leadership` | Firm's own "Team", "Leadership", or "About" page | 85% | 92% |
| Tier 2 | Company Website — General | `company_site_general` | Other firm website pages (press releases, fund pages) | 70% | 88% |
| Tier 2 | LinkedIn Company Page | `linkedin_company` | LinkedIn company "People" tab (api mode only) | 80% | 90% |
| Tier 3 | DuckDuckGo Web Search | `web_search` | Web search results — titles from snippets and third-party pages | 55% | 80% |
| Tier 3 | Third-Party Profile Page | `third_party_profile` | Bloomberg profiles, Crunchbase, PitchBook snippets | 60% | 82% |
| Tier 3 | News / Press Release | `news_mention` | Mentions in press releases or news articles | 50% | 75% |

---

## Scoring Formula

Each candidate receives a `relevance_score` between 0 and 100 composed of five components. The formula is additive with caps to prevent any single signal from dominating.

```
relevance_score = min(100, max(0,
    TitleScore
    + KeywordScore
    + AuthorityScore
    + LocationScore
    + CrossValidationScore
))
```

### Component 1: TitleScore

Range: -30 to +25

The title is matched against `ROLE_TAXONOMY` patterns in priority order. The highest-matching bucket wins.

| Match Result | Score | Example |
|-------------|-------|---------|
| Exact structured credit match (Group A) | +25 | "Head of Structured Credit", "Managing Director – ABS", "CLO Portfolio Manager" |
| Credit-adjacent match | +15 | "Director of Fixed Income", "Senior Credit Analyst", "Head of Leveraged Finance" |
| Board / executive match (Group B) | +20 | "Independent Director", "Chief Executive Officer", "Chairman of the Board" |
| C-suite non-finance match | +10 | "Chief Operating Officer", "Chief Technology Officer" |
| Generic finance match | +5 | "Vice President", "Managing Director" (no division specified) |
| No match (neutral) | 0 | Title present but no pattern match |
| Negative match (HR, admin, marketing) | -30 | "HR Manager", "Marketing Director", "Office Manager", "IT Support" |

### Component 2: KeywordScore

Range: 0 to +30 (capped)

Each keyword signal found in the candidate's title, bio snippet, or extracted text span adds to this score. Signals are cumulative up to the cap.

| Keyword Signal | Points |
|----------------|--------|
| `structured credit` | +10 |
| `asset-backed` / `ABS` | +8 |
| `CLO` / `collateralized loan obligation` | +8 |
| `credit facility` | +6 |
| `senior secured` | +6 |
| `mezzanine` | +6 |
| `direct lending` | +5 |
| `private credit` | +5 |
| `distressed` / `special situations` | +5 |
| `securitization` | +5 |
| `leveraged finance` | +4 |
| `board of directors` | +8 |
| `independent director` | +8 |
| `audit committee` | +6 |
| `compensation committee` | +5 |
| `nomination committee` | +5 |

**Example**: A candidate with title "Head of Asset Backed Finance" whose extracted text mentions "CLO" and "senior secured" would receive: `min(30, 8+8+6)` = +22 keyword score.

### Component 3: AuthorityScore

Range: +5 to +25

Based on the best (highest-tier) source that confirmed this candidate.

| Source Tier | Score | Rationale |
|-------------|-------|-----------|
| Tier 1 (SEC EDGAR, HKEX, DART) | +25 | Regulatory filings — legally required, independently audited |
| Tier 2 (Company website, LinkedIn Company) | +15 | First-party source — firm is responsible for accuracy |
| Tier 3 (Web search, news, third-party) | +5 | Second or third-party — may be outdated or imprecise |

### Component 4: LocationScore

Range: 0 to +10 (or hard cap at 49 for Group A without US signal)

For Group A (structured credit) firms, US location is required. The location signal is derived from: text near the candidate's name, EDGAR filing state, firm's registered state, or IP geolocation of the company domain.

| Condition | Score | Behaviour |
|-----------|-------|-----------|
| US location signal found | +10 | Score proceeds normally |
| No US signal, Group A firm | Hard cap: score <= 49 | `qa_us_gate_failed = True` — record moved to review queue, excluded from final output |
| No US signal, Group B firm | 0 (no penalty) | Non-US is expected for HKEX/KOSDAQ firms |
| US signal, Group B firm | +5 | US-listed or US-operated board member |

**US signal sources** (in priority order):
1. State mentioned near candidate name in SEC EDGAR filing
2. EDGAR filer state (from company registration)
3. Firm's `region` field in `input_firms.csv` is `US`
4. `.com` domain resolving to US IP
5. City/state mentioned in bio snippet (regex: US city names, state abbreviations)

### Component 5: CrossValidationScore

Range: 0 to +10

A candidate earns +10 if their name and title were found in two or more distinct `source_type` categories (not just two URLs of the same type).

| Condition | Score |
|-----------|-------|
| Confirmed by 2+ distinct source types | +10 |
| Confirmed by only 1 source type | 0 |

**Example**: A candidate found in both `edgar_def14a` (Tier 1) and `company_site_leadership` (Tier 2) receives +10. A candidate found in two DuckDuckGo results (both `web_search`) receives 0.

### Score Interpretation

| Score Range | Interpretation | Pipeline Treatment |
|-------------|---------------|-------------------|
| 80–100 | High confidence — clear role match, authoritative source, cross-validated | Final output, CRM-ready |
| 70–79 | Good confidence — strong role match or authoritative source | Final output |
| 60–69 | Moderate confidence — some signals but gaps | Final output with `qa_needs_review = True` if Tier 3 only |
| 50–59 | Low confidence — weak role match or web-only | Review queue |
| <= 49 | Failed gate or very weak match | Excluded from final output; in review queue |

---

## Role Taxonomy

The role taxonomy defines six role buckets. Each bucket has a set of regex patterns (case-insensitive) and a base title score. When a candidate's title matches multiple buckets, the highest-priority bucket wins.

### Bucket A — Structured Credit (Target: Group A firms)

**Base score**: +25
**Description**: Professionals with a direct mandate in structured finance, securitisation, ABS, CLO, or credit facility origination/portfolio management.

**Example qualifying titles**:
- Head of Structured Credit
- Managing Director, Asset Backed Finance
- CLO Portfolio Manager
- VP, Structured Products
- Director, ABS Origination
- Senior Structured Finance Analyst
- Head of Securitization
- Credit Facility Manager

### Bucket B — Credit Adjacent (Secondary target: Group A firms)

**Base score**: +15
**Description**: Professionals in adjacent credit roles who may have structured credit exposure or decision-making influence.

**Example qualifying titles**:
- Head of Fixed Income
- Senior Credit Analyst
- Director, Leveraged Finance
- Head of Private Credit
- Managing Director, Direct Lending
- Chief Credit Officer
- Head of Distressed Debt

### Bucket C — General Finance Leadership (Tertiary: both groups)

**Base score**: +10
**Description**: Senior finance executives with broad mandate — relevant for smaller firms where the CFO or CIO may also oversee structured credit.

**Example qualifying titles**:
- Chief Financial Officer
- Chief Investment Officer
- Head of Capital Markets
- Treasurer
- Managing Director (no division)

### Bucket D — Board Director (Target: Group B firms)

**Base score**: +20
**Description**: Formal board members as disclosed in proxy statements and annual reports.

**Example qualifying titles**:
- Independent Director
- Non-Executive Director
- Director
- Board Member
- Chairman of the Board
- Lead Independent Director

### Bucket E — C-Suite Executive (Target: Group B firms)

**Base score**: +18
**Description**: Named executive officers as disclosed in proxy statements.

**Example qualifying titles**:
- Chief Executive Officer
- President and CEO
- Chief Operating Officer
- Chief Technology Officer
- Chief Medical Officer (biotech)
- Executive Chairman

### Bucket F — Negative (Exclusions)

**Base score**: -30
**Description**: Roles that are definitively not targets. Matching any negative pattern applies a -30 penalty regardless of other signals.

**Example negative titles**:
- HR Manager / Human Resources
- Marketing Director / Head of Marketing
- IT Manager / Systems Administrator
- Office Manager / Administrative Assistant
- Receptionist / Executive Assistant
- Compliance Associate (junior)
- Recruiter / Talent Acquisition

---

## QA and Cleansing Logic

### Deduplication Approach

Deduplication uses the `rapidfuzz` library with `token_sort_ratio` to compare names within the same firm. The `token_sort_ratio` algorithm sorts tokens alphabetically before comparing, making it robust to name order variations (e.g., "Smith, John" vs "John Smith").

**Threshold**: 85 (out of 100). Two candidates are considered duplicates if `token_sort_ratio(name_a, name_b) >= 85` AND they belong to the same `firm_normalized`.

**Merge behaviour**: When duplicates are merged, the merged record retains:
- The highest `relevance_score`
- All unique `source_urls` from both records (concatenated, deduplicated)
- The best (highest-tier) `authority_tier`
- `cross_validated = True` if the two records came from distinct source types
- `merged_from`: list of `person_id` values that were merged

### Name Normalization

Before deduplication, names are normalized:
1. Strip honorific prefixes: `Dr.`, `Prof.`, `Mr.`, `Mrs.`, `Ms.`, `Sir`, `Lord`
2. Strip suffixes: `Jr.`, `Sr.`, `II`, `III`, `IV`, `Ph.D.`, `CFA`, `MBA`
3. Unicode normalization: NFC form, then transliterate CJK names to Latin where a Latin alias is present in the source
4. Case normalization: Title Case
5. Whitespace normalization: collapse multiple spaces, strip leading/trailing

### US Gate Enforcement

For all firms with `target_type = structured_credit` (Group A), a US location signal is mandatory for inclusion in the final `people.csv`. The gate is implemented as a hard score cap: any Group A candidate without a confirmed US signal has their `relevance_score` capped at 49 and `qa_us_gate_failed` set to `True`. These records are written to `review_queue.csv` but not to `people.csv`.

**Rationale**: Altuva's Group A outreach is US-market focused. Including non-US structured credit professionals would dilute the list and waste outreach effort.

**Override**: An analyst can manually set `us_signal = True` in `review_queue.csv` and re-run validation to promote a record to the final output.

### Ambiguous Company Detection

Short person names (fewer than 4 characters, or single-token names that match common company abbreviations) are flagged as `qa_ambiguous_company = True`. These are typically extraction errors where a company acronym was parsed as a person name.

**Examples of ambiguous names that are flagged**: "KKR", "ABS", "CEO", "Li" (without surname context), "Inc"

The threshold for "too short" is a name token count < 2 after normalization, or total character length < 4.

### Review Queue Criteria

A candidate is added to `review_queue.csv` (and excluded from `people.csv`) if any of the following are true:

| Condition | Flag Set |
|-----------|---------|
| `relevance_score <= 49` | — (score threshold) |
| `qa_us_gate_failed = True` | `qa_us_gate_failed` |
| `qa_ambiguous_company = True` | `qa_ambiguous_company` |
| `title_normalized` is empty or None | `qa_missing_title` |
| `source_urls` is empty | `qa_missing_source` |
| Score 50–69 AND `authority_tier = Tier 3` | `qa_needs_review` |
| Score 60–79 AND `cross_validated = False` AND `authority_tier = Tier 3` | `qa_needs_review` |

Records in the review queue are available for human analyst review and can be promoted to the final output after manual validation.

---

## Why This Reduces False Positives

### Problem: Wrong Division Contacts

**Before**: A broad search for "Managing Director at KKR" returns results across all KKR divisions — private equity, real estate, infrastructure, hedge fund solutions, and structured credit.

**Solution**: The role taxonomy applies a +25 bonus only when the title contains explicit structured credit patterns (`structured credit`, `ABS`, `CLO`, `asset-backed`). A "Managing Director, Real Estate" at KKR receives a TitleScore of +5 (generic finance) rather than +25, resulting in a final score typically below 70 — excluded from the primary output. This forces the list toward confirmed structured credit mandates.

### Problem: Stale or Incorrect Titles

**Before**: Web search results may contain outdated titles from profiles, old bios, or press releases.

**Solution**: The AuthorityScore component privileges Tier 1 sources (SEC EDGAR, HKEX) that are filed on a specific date with regulatory accountability. A Tier 1 source receives +25 versus +5 for web search. A candidate confirmed only by web search (Tier 3) has a maximum possible score of 0 + 30 + 5 + 10 + 10 = 55 — below the primary output threshold of 70 unless other signals are strong.

### Problem: Non-Target Roles Slipping Through

**Before**: Keyword matching on "Director" catches HR Directors, Marketing Directors, and IT Directors alongside Finance Directors.

**Solution**: Negative patterns apply a -30 TitleScore penalty for HR, marketing, and administrative roles. A "Marketing Director" at a structured credit firm would receive: -30 (TitleScore) + 5 (AuthorityScore, best case) + 0 (no keyword signals) = maximum possible score well below 50 — moved directly to review queue.

### Problem: Duplicate Contacts Inflating Lists

**Before**: The same person found on a company website and in a web search result appears twice in the output.

**Solution**: RapidFuzz `token_sort_ratio >= 85` deduplication merges these into a single record with both source URLs, and sets `cross_validated = True` — actually improving the score of the merged record while eliminating the duplicate.

### Problem: Non-US Professionals in Group A List

**Before**: A "Head of Structured Credit" at SMBC's Tokyo office could appear in the list even though Altuva is targeting US-market activity.

**Solution**: The US gate hard-caps Group A scores at 49 for any candidate without a confirmed US location signal. These are quarantined in `review_queue.csv`. Only candidates with confirmed US signals (EDGAR filing state, US office address, US city in bio) pass to `people.csv`.
