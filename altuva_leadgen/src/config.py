"""
Altuva Lead Intelligence Engine — Configuration Module.

Centralizes all firm targets, scoring weights, signals, rate limits,
path constants, and output schema definitions.
"""

import os
import logging

# ---------------------------------------------------------------------------
# Directories
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(BASE_DIR, "data", "cache")
OUTPUT_DIR = os.path.join(BASE_DIR, "data", "output")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
LOG_LEVEL = logging.INFO

# ---------------------------------------------------------------------------
# Firm Targets
# ---------------------------------------------------------------------------
# target_type:
#   "structured_credit" → Group A — US-only gate applied
#   "board_exec"        → Group B — no US gate; global
#
# edgar_cik: string (zero-padded to 10 digits) or None
# ticker: "EXCHANGE:SYMBOL" or None
# exchange: short exchange code or None
# region: ISO 3166-1 alpha-2 or "US" / "HK" / "KR"

FIRM_TARGETS = {
    # -----------------------------------------------------------------------
    # Group A — Structured Credit (US-only gate)
    # -----------------------------------------------------------------------
    "kkr": {
        "firm_id": "kkr",
        "firm_normalized": "KKR",
        "firm_domain": "kkr.com",
        "target_type": "structured_credit",
        "ticker": None,
        "exchange": None,
        "edgar_cik": None,
        "region": "US",
        "base_url": "https://www.kkr.com",
        "ir_url": "https://ir.kkr.com",
        "notes": "KKR & Co. Inc. — global investment firm, private partnership structure",
    },
    "smbc": {
        "firm_id": "smbc",
        "firm_normalized": "Sumitomo Mitsui Banking Corporation",
        "firm_domain": "smbc.co.jp",
        "target_type": "structured_credit",
        "ticker": None,
        "exchange": None,
        "edgar_cik": None,
        "region": "US",
        "base_url": "https://www.smbc.co.jp",
        "ir_url": "https://www.smbc.co.jp/global/",
        "aliases": [
            "Sumitomo Mitsui",
            "SMBC",
            "Sumitomo Mitusi Banking Corporation",
            "Sumitomo Mitsui Financial Group",
            "SMFG",
        ],
        "notes": "Major Japanese bank with US structured credit desk in New York",
    },
    "marathon_asset": {
        "firm_id": "marathon_asset",
        "firm_normalized": "Marathon Asset Management",
        "firm_domain": "marathonfund.com",
        "target_type": "structured_credit",
        "ticker": None,
        "exchange": None,
        "edgar_cik": None,
        "region": "US",
        "base_url": "https://www.marathonfund.com",
        "ir_url": None,
        "aliases": [
            "Marathon AM",
            "Marathon Fund",
        ],
        "notes": "Alternative credit manager; HQ New York",
    },
    "tcw_group": {
        "firm_id": "tcw_group",
        "firm_normalized": "TCW Group",
        "firm_domain": "tcw.com",
        "target_type": "structured_credit",
        "ticker": None,
        "exchange": None,
        "edgar_cik": None,
        "region": "US",
        "base_url": "https://www.tcw.com",
        "ir_url": None,
        "aliases": [
            "TCW",
            "Trust Company of the West",
        ],
        "notes": "Fixed income and structured credit asset manager; HQ Los Angeles",
    },
    "400_capital": {
        "firm_id": "400_capital",
        "firm_normalized": "400 Capital Management",
        "firm_domain": "400capital.com",
        "target_type": "structured_credit",
        "ticker": None,
        "exchange": None,
        "edgar_cik": None,
        "region": "US",
        "base_url": "https://www.400capital.com",
        "ir_url": None,
        "aliases": [
            "400 Capital",
            "Four Hundred Capital",
        ],
        "notes": "Structured credit hedge fund; New York",
    },
    # -----------------------------------------------------------------------
    # Group B — Board/Executive (no US gate; global)
    # -----------------------------------------------------------------------
    "aclarion": {
        "firm_id": "aclarion",
        "firm_normalized": "Aclarion Inc",
        "firm_domain": "aclarion.com",
        "target_type": "board_exec",
        "ticker": "ACON",
        "exchange": "NASDAQCM",
        "edgar_cik": "0001410172",
        "region": "US",
        "base_url": "https://www.aclarion.com",
        "ir_url": "https://ir.aclarion.com",
        "aliases": [
            "Aclarion",
            "Nocimed",
        ],
        "notes": "Formerly Nocimed; NASDAQ Capital Market listed; healthcare tech",
    },
    "galmed_pharma": {
        "firm_id": "galmed_pharma",
        "firm_normalized": "Galmed Pharmaceuticals Ltd",
        "firm_domain": "galmedpharma.com",
        "target_type": "board_exec",
        "ticker": "GLMD",
        "exchange": "NASDAQCM",
        "edgar_cik": "0001578453",
        "region": "IL",
        "base_url": "https://www.galmedpharma.com",
        "ir_url": "https://ir.galmedpharma.com",
        "aliases": [
            "Galmed",
            "Galmed Pharma",
        ],
        "notes": "Israeli pharma listed on NASDAQ Capital Market",
    },
    "new_century_hk": {
        "firm_id": "new_century_hk",
        "firm_normalized": "New Century Group Hong Kong Limited",
        "firm_domain": "newcenturygroup.com.hk",
        "target_type": "board_exec",
        "ticker": "234",
        "exchange": "SEHK",
        "edgar_cik": None,
        "region": "HK",
        "base_url": "https://www.newcenturygroup.com.hk",
        "ir_url": None,
        "aliases": [
            "New Century Group",
            "新世紀集團",
        ],
        "notes": "Hong Kong listed; SEHK stock code 234",
    },
    "capital_estate_hk": {
        "firm_id": "capital_estate_hk",
        "firm_normalized": "Capital Estate Limited",
        "firm_domain": "capitalestatelimited.com",
        "target_type": "board_exec",
        "ticker": "193",
        "exchange": "SEHK",
        "edgar_cik": None,
        "region": "HK",
        "base_url": "https://www.capitalestatelimited.com",
        "ir_url": None,
        "aliases": [
            "Capital Estate",
            "首都地產",
        ],
        "notes": "Hong Kong listed; SEHK stock code 193; property",
    },
    "heng_sheng_holding": {
        "firm_id": "heng_sheng_holding",
        "firm_normalized": "Heng Sheng Holding Group Limited",
        "firm_domain": None,
        "target_type": "board_exec",
        "ticker": "A900270",
        "exchange": "KOSDAQ",
        "edgar_cik": None,
        "region": "KR",
        "base_url": None,
        "ir_url": None,
        "aliases": [
            "Heng Sheng Holding",
            "Heng Sheng",
            "恒盛控股集團",
        ],
        "notes": "KOSDAQ listed; Korean stock code A900270; domain TBD",
    },
}

# ---------------------------------------------------------------------------
# Scoring Weights
# ---------------------------------------------------------------------------
SCORING_WEIGHTS = {
    # Source trustworthiness (applied to base score)
    "source_sec_edgar": 1.0,
    "source_hkex": 0.95,
    "source_kosdaq_dart": 0.90,
    "source_company_site": 0.75,
    "source_web_search": 0.50,
    "source_pdf_annual_report": 0.90,

    # Role signal boosts (additive on 0–1 scale before normalization)
    "role_c_suite": 0.30,
    "role_managing_director": 0.25,
    "role_director": 0.20,
    "role_vp": 0.15,
    "role_partner": 0.20,
    "role_principal": 0.15,
    "role_associate": 0.05,
    "role_analyst": 0.03,

    # Keyword signal boosts
    "keyword_structured_credit": 0.20,
    "keyword_clo": 0.18,
    "keyword_abs": 0.15,
    "keyword_mbs": 0.15,
    "keyword_cmbs": 0.15,
    "keyword_rmbs": 0.15,
    "keyword_credit_risk": 0.12,
    "keyword_securitization": 0.18,
    "keyword_fixed_income": 0.10,
    "keyword_leveraged_finance": 0.12,

    # US signal boost (for structured_credit group only)
    "us_location_confirmed": 0.25,

    # Confidence in extraction method
    "parser_rules": 1.0,
    "parser_hybrid": 0.80,
    "parser_llm": 0.70,

    # Penalty — apply as multiplier
    "penalty_no_title": 0.50,
    "penalty_no_location": 0.80,
    "penalty_ambiguous_name": 0.70,
}

# ---------------------------------------------------------------------------
# Role Title Signals — maps normalized title fragments to role categories
# ---------------------------------------------------------------------------
ROLE_TITLE_SIGNALS = {
    "chief_executive": [
        "chief executive officer",
        "chief executive",
        "ceo",
        "co-chief executive",
        "co-ceo",
    ],
    "chief_financial": [
        "chief financial officer",
        "cfo",
        "chief finance officer",
    ],
    "chief_investment": [
        "chief investment officer",
        "cio",
        "co-cio",
    ],
    "chief_operating": [
        "chief operating officer",
        "coo",
    ],
    "chief_risk": [
        "chief risk officer",
        "cro",
    ],
    "chief_credit": [
        "chief credit officer",
    ],
    "c_suite_other": [
        "chief",
        "c-suite",
    ],
    "managing_director": [
        "managing director",
        "md",
        "managing partner",
        "co-managing director",
    ],
    "executive_director": [
        "executive director",
    ],
    "director": [
        "director",
        "board director",
        "non-executive director",
        "independent director",
        "independent non-executive director",
        "ined",
        "ned",
    ],
    "partner": [
        "partner",
        "senior partner",
        "equity partner",
    ],
    "vice_president": [
        "vice president",
        "vp",
        "svp",
        "evp",
        "senior vice president",
        "executive vice president",
    ],
    "principal": [
        "principal",
        "senior principal",
    ],
    "portfolio_manager": [
        "portfolio manager",
        "pm",
        "senior portfolio manager",
        "co-portfolio manager",
    ],
    "associate": [
        "associate",
        "senior associate",
    ],
    "analyst": [
        "analyst",
        "senior analyst",
        "research analyst",
    ],
    "chairman": [
        "chairman",
        "chairwoman",
        "chairperson",
        "chair",
        "co-chairman",
    ],
    "president": [
        "president",
        "co-president",
        "vice chairman",
        "vice-chairman",
    ],
    "general_counsel": [
        "general counsel",
        "chief legal officer",
        "clo",
        "chief compliance officer",
        "cco",
    ],
    "head_of": [
        "head of",
        "head,",
        "global head",
        "co-head",
    ],
    "treasurer": [
        "treasurer",
        "chief treasury officer",
    ],
    "secretary": [
        "company secretary",
        "corporate secretary",
        "secretary",
    ],
}

# ---------------------------------------------------------------------------
# Keyword Signals — structured credit / board relevance
# ---------------------------------------------------------------------------
KEYWORD_SIGNALS = [
    # Structured credit instruments
    "structured credit",
    "structured finance",
    "structured products",
    "collateralized loan obligation",
    "clo",
    "clo manager",
    "asset-backed security",
    "asset-backed securities",
    "abs",
    "mortgage-backed security",
    "mortgage-backed securities",
    "mbs",
    "commercial mortgage-backed",
    "cmbs",
    "residential mortgage-backed",
    "rmbs",
    "cdo",
    "collateralized debt obligation",
    "securitization",
    "securitisation",
    "credit risk transfer",
    "crt",
    "whole loan",
    "warehouse lending",
    "warehouse facility",
    "agency mbs",
    "non-agency",
    "private label",
    "credit tranche",
    "senior tranche",
    "mezzanine tranche",
    "subordinated tranche",

    # Credit / fixed income roles
    "fixed income",
    "credit portfolio",
    "leveraged finance",
    "leveraged credit",
    "distressed credit",
    "distressed debt",
    "direct lending",
    "private credit",
    "alternative credit",
    "credit investing",
    "high yield",
    "investment grade",
    "corporate credit",
    "credit research",
    "credit analysis",
    "loan origination",
    "loan portfolio",
    "debt capital markets",
    "dcm",
    "structured lending",
    "structured solutions",

    # Board / governance (Group B)
    "board of directors",
    "independent director",
    "audit committee",
    "remuneration committee",
    "nomination committee",
    "corporate governance",
    "executive director",
    "non-executive director",
    "chairman",
    "chief executive",
    "managing director",
]

# ---------------------------------------------------------------------------
# Safe-Mode Sources (no API keys required)
# ---------------------------------------------------------------------------
SAFE_MODE_SOURCES = [
    "duckduckgo_html",
    "sec_edgar",
    "company_site",
    "hkex_public",
    "krx_kind",
    "dart_fss",
    "pdf_annual_report",
]

# ---------------------------------------------------------------------------
# Output Schema — people.csv column order
# ---------------------------------------------------------------------------
OUTPUT_COLUMNS = [
    "firm_id",
    "firm_normalized",
    "target_type",
    "region",
    "candidate_name",
    "candidate_title",
    "candidate_title_category",
    "linkedin_url",
    "email",
    "phone",
    "location_raw",
    "us_signal",
    "score",
    "score_breakdown",
    "source_type",
    "source_url",
    "extracted_text_span",
    "parser_method",
    "retrieved_at",
    "dedup_key",
    "notes",
]

# ---------------------------------------------------------------------------
# Rate Limit Defaults (requests per second unless noted)
# ---------------------------------------------------------------------------
RATE_LIMIT_DEFAULTS = {
    "duckduckgo": 0.5,          # 1 req / 2 sec
    "sec_edgar": 10.0,          # 10 req / sec (EDGAR fair use)
    "hkex": 1.0,                # 1 req / sec
    "krx_kind": 0.5,            # 1 req / 2 sec
    "dart_fss": 1.0,            # 1 req / sec
    "company_site": 1.0,        # 1 req / sec per domain
    "default": 0.5,             # conservative default
}

# ---------------------------------------------------------------------------
# HTTP Settings
# ---------------------------------------------------------------------------
HTTP_TIMEOUT_SECONDS = 30
HTTP_MAX_RETRIES = 3
HTTP_BACKOFF_FACTOR = 2.0
HTTP_MAX_CONTENT_BYTES = 10 * 1024 * 1024  # 10 MB

# ---------------------------------------------------------------------------
# PDF Settings
# ---------------------------------------------------------------------------
PDF_MAX_BYTES = 50 * 1024 * 1024  # 50 MB
PDF_MAX_PAGES_TO_SCAN = 200

# ---------------------------------------------------------------------------
# Extraction Settings
# ---------------------------------------------------------------------------
SNIPPET_WINDOW_CHARS = 300
MIN_NAME_TOKENS = 2
MAX_NAME_TOKENS = 6
DEDUP_SIMILARITY_THRESHOLD = 0.85
