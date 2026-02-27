"""
Altuva Lead Intelligence Engine — Text Utility Module.

Pure text processing helpers: whitespace cleaning, HTML stripping, keyword
detection, snippet extraction, email/URL harvesting, and unicode normalization.
No I/O performed in this module.
"""

import re
import unicodedata
from typing import List, Tuple

# ---------------------------------------------------------------------------
# Structured credit keyword list (lower-case for matching)
# ---------------------------------------------------------------------------
_STRUCTURED_CREDIT_KEYWORDS: List[str] = [
    "structured credit",
    "structured finance",
    "structured products",
    "collateralized loan obligation",
    "clo",
    "clo manager",
    "asset-backed security",
    "asset-backed securities",
    "asset backed security",
    "asset backed securities",
    "abs",
    "mortgage-backed security",
    "mortgage-backed securities",
    "mortgage backed security",
    "mortgage backed securities",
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
]

# ---------------------------------------------------------------------------
# Email pattern
# ---------------------------------------------------------------------------
_EMAIL_PATTERN = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# LinkedIn URL pattern
# ---------------------------------------------------------------------------
_LINKEDIN_PATTERN = re.compile(
    r"https?://(?:www\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# HTML tag pattern
# ---------------------------------------------------------------------------
_HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
_HTML_ENTITY_PATTERN = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);")

_HTML_ENTITIES: dict[str, str] = {
    "&amp;": "&",
    "&lt;": "<",
    "&gt;": ">",
    "&quot;": '"',
    "&apos;": "'",
    "&nbsp;": " ",
    "&ndash;": "–",
    "&mdash;": "—",
    "&lsquo;": "'",
    "&rsquo;": "'",
    "&ldquo;": '"',
    "&rdquo;": '"',
    "&hellip;": "...",
    "&copy;": "©",
    "&reg;": "®",
    "&trade;": "™",
}


def normalize_unicode(s: str) -> str:
    """
    Normalize a string to NFC unicode form.

    Ensures consistent byte-level representation of composed characters.
    Returns empty string for non-string input.
    """
    if not isinstance(s, str):
        return ""
    return unicodedata.normalize("NFC", s)


def clean_whitespace(s: str) -> str:
    """
    Normalize whitespace in a string.

    Replaces all whitespace sequences (spaces, tabs, newlines, carriage returns,
    form feeds, vertical tabs) with a single space. Strips leading and trailing
    whitespace. Returns empty string for non-string input.
    """
    if not isinstance(s, str):
        return ""
    s = normalize_unicode(s)
    s = re.sub(r"[\r\n\t\f\v]+", " ", s)
    s = re.sub(r" {2,}", " ", s)
    return s.strip()


def strip_html_tags(html: str) -> str:
    """
    Remove HTML tags from a string and decode common HTML entities.

    Does not parse the HTML DOM; uses regex for speed and simplicity. Suitable
    for extracting plain text from simple HTML fragments. Block-level tags
    (div, p, br, li, etc.) are replaced with newlines before stripping.

    Args:
        html: HTML string to process.

    Returns:
        Plain text with tags stripped and entities decoded.
    """
    if not isinstance(html, str):
        return ""

    # Replace block-level tags with newline
    block_tags = re.compile(
        r"</?(?:div|p|br|li|ul|ol|section|article|header|footer|h[1-6]|table|tr|td|th|blockquote)[^>]*>",
        re.IGNORECASE,
    )
    text = block_tags.sub("\n", html)

    # Strip remaining tags
    text = _HTML_TAG_PATTERN.sub("", text)

    # Decode named entities (known)
    for entity, replacement in _HTML_ENTITIES.items():
        text = text.replace(entity, replacement)

    # Decode numeric entities
    def decode_numeric(m: re.Match) -> str:
        entity = m.group(0)
        try:
            if entity.startswith("&#x"):
                return chr(int(entity[3:-1], 16))
            elif entity.startswith("&#"):
                return chr(int(entity[2:-1]))
        except (ValueError, OverflowError):
            pass
        return entity

    text = _HTML_ENTITY_PATTERN.sub(decode_numeric, text)

    # Normalize whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = clean_whitespace(text)
    return text


def truncate(s: str, max_len: int = 500) -> str:
    """
    Truncate a string to at most max_len characters.

    If truncation occurs, appends "..." to indicate the string was cut.
    Truncation happens at max_len - 3 to accommodate the ellipsis.

    Args:
        s: Input string.
        max_len: Maximum allowed length including ellipsis. Must be >= 4.

    Returns:
        Original string if within limit; truncated string with "..." otherwise.
    """
    if not isinstance(s, str):
        return ""
    if max_len < 4:
        max_len = 4
    if len(s) <= max_len:
        return s
    return s[: max_len - 3] + "..."


def extract_snippet(text: str, keyword: str, window: int = 200) -> str:
    """
    Extract a text snippet surrounding the first occurrence of a keyword.

    Finds the keyword (case-insensitive) in text and returns up to `window`
    characters before and after the match. The returned snippet is stripped and
    whitespace-normalized.

    Args:
        text: Source text to search.
        keyword: Keyword to locate.
        window: Number of characters to include on each side of the match.

    Returns:
        Snippet string, or the first `window * 2` characters of text if the
        keyword is not found.
    """
    if not isinstance(text, str) or not isinstance(keyword, str):
        return ""

    lower_text = text.lower()
    lower_keyword = keyword.lower()

    idx = lower_text.find(lower_keyword)
    if idx == -1:
        # Keyword not found — return leading portion
        return clean_whitespace(text[: window * 2])

    start = max(0, idx - window)
    end = min(len(text), idx + len(keyword) + window)
    snippet = text[start:end]
    return clean_whitespace(snippet)


def contains_structured_credit_keywords(text: str) -> Tuple[bool, List[str]]:
    """
    Check whether text contains any structured credit / board-relevance keywords.

    Performs case-insensitive substring matching against the module-level
    _STRUCTURED_CREDIT_KEYWORDS list. Returns a tuple of:
    - bool: True if at least one keyword was found.
    - list[str]: All matched keywords (deduplicated, in order of first match).

    Args:
        text: Plain text string to search.

    Returns:
        (found: bool, matched_keywords: list[str])
    """
    if not isinstance(text, str) or not text:
        return (False, [])

    lower = text.lower()
    matched: List[str] = []
    seen: set[str] = set()

    for kw in _STRUCTURED_CREDIT_KEYWORDS:
        if kw not in seen and kw in lower:
            matched.append(kw)
            seen.add(kw)

    return (len(matched) > 0, matched)


def extract_emails_from_text(text: str) -> List[str]:
    """
    Extract all email addresses from a text string.

    Uses a permissive regex that matches most valid email formats. Duplicates
    are removed while preserving first-occurrence order.

    Args:
        text: Source text.

    Returns:
        List of unique email address strings (lower-cased).
    """
    if not isinstance(text, str):
        return []

    matches = _EMAIL_PATTERN.findall(text)
    seen: set[str] = set()
    result: List[str] = []
    for m in matches:
        normalized = m.lower().strip()
        if normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result


def extract_linkedin_urls(text: str) -> List[str]:
    """
    Extract all LinkedIn profile URLs from a text string.

    Matches URLs of the form https://www.linkedin.com/in/<profile-slug>.
    Duplicates are removed while preserving first-occurrence order.

    Args:
        text: Source text (may include HTML or plain text).

    Returns:
        List of unique LinkedIn profile URL strings.
    """
    if not isinstance(text, str):
        return []

    matches = _LINKEDIN_PATTERN.findall(text)
    seen: set[str] = set()
    result: List[str] = []
    for m in matches:
        # Normalize trailing slash
        url = m.rstrip("/")
        lower_url = url.lower()
        if lower_url not in seen:
            seen.add(lower_url)
            result.append(url)
    return result
