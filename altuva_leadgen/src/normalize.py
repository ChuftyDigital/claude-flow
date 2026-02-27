"""
Altuva Lead Intelligence Engine — Normalization Module.

Provides deterministic normalization helpers for names, titles, firm names,
domains, emails, and geographic signals. All functions are pure (no I/O).
"""

import hashlib
import re
import unicodedata
from typing import Optional, Tuple
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# US geographic signal data
# ---------------------------------------------------------------------------
_US_STATES_FULL = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
    "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho",
    "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana",
    "maine", "maryland", "massachusetts", "michigan", "minnesota",
    "mississippi", "missouri", "montana", "nebraska", "nevada",
    "new hampshire", "new jersey", "new mexico", "new york", "north carolina",
    "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania",
    "rhode island", "south carolina", "south dakota", "tennessee", "texas",
    "utah", "vermont", "virginia", "washington", "west virginia",
    "wisconsin", "wyoming", "district of columbia",
}

_US_STATE_ABBREVS = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}

_US_MAJOR_CITIES = {
    "new york", "los angeles", "chicago", "houston", "phoenix", "philadelphia",
    "san antonio", "san diego", "dallas", "san jose", "austin", "jacksonville",
    "fort worth", "columbus", "charlotte", "indianapolis", "san francisco",
    "seattle", "denver", "washington", "nashville", "oklahoma city",
    "el paso", "boston", "portland", "las vegas", "memphis", "louisville",
    "baltimore", "milwaukee", "albuquerque", "tucson", "fresno", "sacramento",
    "mesa", "kansas city", "atlanta", "omaha", "colorado springs", "raleigh",
    "long beach", "virginia beach", "minneapolis", "tampa", "new orleans",
    "honolulu", "anaheim", "lexington", "stockton", "corpus christi",
    "riverside", "santa ana", "st. louis", "pittsburgh", "anchorage",
    "greenwich", "stamford", "hartford", "bridgeport", "new haven",
    "jersey city", "newark", "hoboken", "white plains", "purchase",
    "midtown", "lower manhattan", "upper east side", "wall street",
    "midtown manhattan", "financial district",
}

_US_COUNTRY_STRINGS = {
    "united states",
    "united states of america",
    "usa",
    "u.s.a.",
    "u.s.",
    "us",
    "america",
}

# ---------------------------------------------------------------------------
# Firm name normalization aliases
# ---------------------------------------------------------------------------
_FIRM_ALIASES: dict[str, str] = {
    # SMBC variants
    "sumitomo mitusi banking corporation": "Sumitomo Mitsui Banking Corporation",
    "sumitomo mitusi": "Sumitomo Mitsui Banking Corporation",
    "sumitomo mitsui financial group": "Sumitomo Mitsui Banking Corporation",
    "sumitomo mitsui": "Sumitomo Mitsui Banking Corporation",
    "smbc": "Sumitomo Mitsui Banking Corporation",
    "smfg": "Sumitomo Mitsui Banking Corporation",
    # KKR
    "kkr & co.": "KKR",
    "kkr & co. inc.": "KKR",
    "kkr & co": "KKR",
    "kohlberg kravis roberts": "KKR",
    # Marathon
    "marathon am": "Marathon Asset Management",
    "marathon fund": "Marathon Asset Management",
    # TCW
    "tcw": "TCW Group",
    "trust company of the west": "TCW Group",
    # 400 Capital
    "400 capital": "400 Capital Management",
    "four hundred capital": "400 Capital Management",
    # Aclarion
    "nocimed": "Aclarion Inc",
    "aclarion": "Aclarion Inc",
    # Galmed
    "galmed": "Galmed Pharmaceuticals Ltd",
    "galmed pharma": "Galmed Pharmaceuticals Ltd",
    # New Century HK
    "new century group": "New Century Group Hong Kong Limited",
    # Capital Estate
    "capital estate": "Capital Estate Limited",
    # Heng Sheng
    "heng sheng holding": "Heng Sheng Holding Group Limited",
    "heng sheng": "Heng Sheng Holding Group Limited",
}


def normalize_unicode(s: str) -> str:
    """
    Normalize unicode characters to NFC form.

    Converts ligatures and composed characters to canonical decomposed then
    recomposed form, ensuring consistent byte representation without stripping
    non-ASCII content.
    """
    if not isinstance(s, str):
        return ""
    return unicodedata.normalize("NFC", s)


def normalize_name(s: str) -> str:
    """
    Normalize a person's full name.

    Steps:
    1. Unicode NFC normalization.
    2. Strip leading/trailing whitespace.
    3. Collapse internal whitespace runs to single spaces.
    4. Title-case each token while preserving known particles (de, van, von, etc.).

    Returns an empty string if input is blank or not a string.
    """
    if not isinstance(s, str):
        return ""
    s = normalize_unicode(s)
    s = s.strip()
    # Collapse whitespace
    s = re.sub(r"\s+", " ", s)
    if not s:
        return ""

    # Particles that should remain lower-case when not at start
    particles = {"de", "da", "di", "del", "della", "van", "von", "der", "den",
                 "la", "le", "les", "al", "el", "bin", "binti", "bt", "ben"}

    tokens = s.split()
    result = []
    for i, token in enumerate(tokens):
        lower = token.lower()
        # Preserve hyphenated names: John-Paul → John-Paul
        if "-" in token:
            parts = token.split("-")
            token = "-".join(p.capitalize() for p in parts)
            result.append(token)
        elif i > 0 and lower in particles:
            result.append(lower)
        else:
            result.append(token.capitalize())
    return " ".join(result)


def normalize_title(s: str) -> str:
    """
    Normalize a job title string.

    Steps:
    1. Unicode normalization.
    2. Strip and collapse whitespace.
    3. Consistent sentence-case (first letter of each significant word capitalized).
    4. Preserve known acronyms: CEO, CFO, CIO, COO, CRO, MD, VP, EVP, SVP.

    Returns empty string for blank or non-string input.
    """
    if not isinstance(s, str):
        return ""
    s = normalize_unicode(s)
    s = s.strip()
    s = re.sub(r"\s+", " ", s)
    if not s:
        return ""

    # Acronyms to always upper-case
    keep_upper = {
        "ceo", "cfo", "cio", "coo", "cro", "cco", "clo", "cto",
        "md", "vp", "evp", "svp", "avp", "svp", "gm",
        "ined", "ned", "esg", "ir", "llc", "lp", "llp",
        "abs", "mbs", "cdo", "clo", "rmbs", "cmbs",
        "us", "usa", "uk", "hk", "emea", "apac",
    }
    minor_words = {"of", "and", "the", "in", "at", "for", "a", "an", "to", "by", "&"}

    tokens = s.split()
    result = []
    for i, token in enumerate(tokens):
        # Strip trailing punctuation for lookup, preserve it
        suffix = ""
        base = token
        if token and token[-1] in ".,;:":
            suffix = token[-1]
            base = token[:-1]

        lower = base.lower()
        if lower in keep_upper:
            result.append(base.upper() + suffix)
        elif i > 0 and lower in minor_words:
            result.append(lower + suffix)
        else:
            result.append(base.capitalize() + suffix)
    return " ".join(result)


def normalize_firm_name(s: str) -> str:
    """
    Normalize a firm name string, resolving known aliases and misspellings.

    Example: "Sumitomo Mitusi" → "Sumitomo Mitsui Banking Corporation"

    Returns the normalized canonical name, or the title-cased input if no alias
    is found.
    """
    if not isinstance(s, str):
        return ""
    s = normalize_unicode(s)
    s = s.strip()
    s = re.sub(r"\s+", " ", s)
    if not s:
        return ""

    lookup_key = s.lower().strip(" .,")
    if lookup_key in _FIRM_ALIASES:
        return _FIRM_ALIASES[lookup_key]

    # Title-case fallback
    return s.title()


def generate_firm_id(firm_name: str) -> str:
    """
    Generate a stable, short firm identifier from a firm name.

    Uses MD5 of the lower-cased, whitespace-collapsed firm name, returning the
    first 12 hex characters. Deterministic — same input always yields same ID.
    """
    if not isinstance(firm_name, str):
        raise ValueError("firm_name must be a string")
    key = re.sub(r"\s+", " ", firm_name.strip().lower())
    return hashlib.md5(key.encode("utf-8")).hexdigest()[:12]


def detect_us_signal(text: str, location: Optional[str] = None) -> bool:
    """
    Detect whether text (or an explicit location string) contains US geographic signals.

    Checks for:
    - US country strings ("United States", "USA", "U.S.", etc.)
    - US state full names ("New York", "California", etc.)
    - US state abbreviations (", NY", ", CA", etc.) — guarded by punctuation context
    - US major city names ("New York City", "Chicago", etc.)

    The location parameter is prepended to the search text if provided, giving
    it priority. Returns True if any US signal is found.
    """
    combined = ""
    if location:
        combined = location + " " + text
    else:
        combined = text

    if not combined:
        return False

    lower = combined.lower()

    # Country strings
    for us_str in _US_COUNTRY_STRINGS:
        if us_str in lower:
            return True

    # State full names
    for state in _US_STATES_FULL:
        # Use word boundary to avoid partial matches (e.g. "Georgia" country)
        pattern = r"\b" + re.escape(state) + r"\b"
        if re.search(pattern, lower):
            return True

    # State abbreviations — require comma or slash or bracket context to reduce
    # false positives (e.g. "NY", "CA" are too short to match standalone)
    abbrev_pattern = r"(?:,\s*|[\(\[/])(" + "|".join(_US_STATE_ABBREVS) + r")\b"
    if re.search(abbrev_pattern, combined):
        return True

    # Major US cities
    for city in _US_MAJOR_CITIES:
        pattern = r"\b" + re.escape(city) + r"\b"
        if re.search(pattern, lower):
            return True

    return False


def parse_exchange(ticker_str: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Parse a ticker string in the format "EXCHANGE:SYMBOL" into components.

    Returns (symbol, exchange, region) where region is inferred from exchange.

    Examples:
        "NASDAQCM:ACON" → ("ACON", "NASDAQCM", "US")
        "SEHK:234"       → ("234", "SEHK", "HK")
        "KOSDAQ:A900270" → ("A900270", "KOSDAQ", "KR")
        "ACON"           → ("ACON", None, None)
        ""               → (None, None, None)
    """
    if not ticker_str or not isinstance(ticker_str, str):
        return (None, None, None)

    ticker_str = ticker_str.strip()
    if not ticker_str:
        return (None, None, None)

    _exchange_region_map = {
        "NASDAQ": "US",
        "NASDAQCM": "US",
        "NASDAQGS": "US",
        "NYSE": "US",
        "NYSEARCA": "US",
        "AMEX": "US",
        "SEHK": "HK",
        "HKEX": "HK",
        "KOSDAQ": "KR",
        "KRX": "KR",
        "TSE": "JP",
        "LSE": "GB",
        "ASX": "AU",
        "TSX": "CA",
    }

    if ":" in ticker_str:
        parts = ticker_str.split(":", 1)
        exchange = parts[0].strip().upper()
        symbol = parts[1].strip().upper()
        region = _exchange_region_map.get(exchange)
        return (symbol, exchange, region)

    # No exchange prefix — symbol only
    return (ticker_str.upper(), None, None)


def clean_url(url: str) -> Optional[str]:
    """
    Normalize and validate a URL string.

    Steps:
    1. Strip whitespace.
    2. Add https:// scheme if missing.
    3. Lower-case the scheme and netloc.
    4. Remove trailing slash from path if path == "/".
    5. Validate that netloc is non-empty and contains a dot.

    Returns the cleaned URL string, or None if the URL is invalid.
    """
    if not isinstance(url, str):
        return None
    url = url.strip()
    if not url:
        return None

    # Add scheme if missing
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url

    try:
        parsed = urlparse(url)
    except Exception:
        return None

    netloc = parsed.netloc.lower()
    scheme = parsed.scheme.lower()

    if not netloc or "." not in netloc:
        return None

    # Reconstruct, lowering scheme and netloc
    path = parsed.path
    if path == "/":
        path = ""

    cleaned = f"{scheme}://{netloc}{path}"
    if parsed.query:
        cleaned += f"?{parsed.query}"
    if parsed.fragment:
        cleaned += f"#{parsed.fragment}"

    return cleaned


def extract_domain(url_or_email: str) -> Optional[str]:
    """
    Extract the domain from a URL or email address.

    For URLs: returns the netloc (lower-cased), stripping "www." prefix.
    For emails: returns the part after "@".
    Returns None for invalid/empty input.

    Examples:
        "https://www.kkr.com/about" → "kkr.com"
        "john@smbc.co.jp"           → "smbc.co.jp"
        "tcw.com"                   → "tcw.com"
    """
    if not isinstance(url_or_email, str):
        return None
    s = url_or_email.strip()
    if not s:
        return None

    # Email detection
    if "@" in s and not s.startswith("http"):
        parts = s.split("@")
        if len(parts) == 2:
            return parts[1].lower().strip()
        return None

    # URL
    if not re.match(r"^https?://", s, re.IGNORECASE):
        s = "https://" + s

    try:
        parsed = urlparse(s)
        netloc = parsed.netloc.lower()
        # Strip www.
        if netloc.startswith("www."):
            netloc = netloc[4:]
        if netloc and "." in netloc:
            return netloc
    except Exception:
        pass

    return None


def normalize_email(email: str) -> Optional[str]:
    """
    Normalize an email address to lower-case with stripped whitespace.

    Returns None if the string does not look like a valid email (missing @ or dot
    in domain part). Does not perform full RFC 5321 validation.
    """
    if not isinstance(email, str):
        return None
    email = email.strip().lower()
    if not email:
        return None

    if "@" not in email:
        return None

    parts = email.split("@")
    if len(parts) != 2:
        return None

    local, domain = parts
    if not local or not domain or "." not in domain:
        return None

    return f"{local}@{domain}"
