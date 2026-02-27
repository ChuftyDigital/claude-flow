"""Email inference module for lead intelligence (SAFE mode — no paid APIs)."""
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Regex to extract email addresses from text
_EMAIL_RE = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
    re.IGNORECASE,
)

# Common first-name-based patterns
_PATTERN_LABELS = {
    "first.last": "{first}.{last}",
    "flast": "{f}{last}",
    "firstlast": "{first}{last}",
    "firstname": "{first}",
    "first_last": "{first}_{last}",
    "lastfirst": "{last}{first}",
    "last.first": "{last}.{first}",
    "f.last": "{f}.{last}",
}

# Patterns tried in order for inference when no discovered pattern exists
_DEFAULT_PATTERN_ORDER = [
    "first.last",
    "flast",
    "firstlast",
    "firstname",
]


def _extract_name_parts(name: str) -> tuple:
    """Extract first name, last name, and first initial from a full name.

    Args:
        name: Full person name string (normalized or raw).

    Returns:
        Tuple of (first, last, initial) all lowercase strings.
        Returns ('', '', '') if the name cannot be parsed.
    """
    if not name:
        return "", "", ""
    parts = name.strip().split()
    if len(parts) < 2:
        return "", "", ""
    first = parts[0].lower()
    last = parts[-1].lower()
    initial = first[0] if first else ""
    return first, last, initial


def _build_email(pattern: str, first: str, last: str, initial: str, domain: str) -> str:
    """Build an email address from a pattern template.

    Args:
        pattern: Pattern key from _PATTERN_LABELS.
        first: First name (lowercase).
        last: Last name (lowercase).
        initial: First initial (lowercase).
        domain: Email domain (e.g., 'example.com').

    Returns:
        Constructed email string or empty string if parts are missing.
    """
    if not domain or not first or not last:
        return ""
    template = _PATTERN_LABELS.get(pattern, "")
    if not template:
        return ""
    local = (
        template
        .replace("{first}", first)
        .replace("{last}", last)
        .replace("{f}", initial)
    )
    return f"{local}@{domain}"


def _detect_pattern_from_email(email: str, name: str) -> Optional[str]:
    """Detect which pattern was used to construct a known email address.

    Compares the local part of the email against all known patterns for the
    given person name.

    Args:
        email: Known email address string.
        name: Full person name string.

    Returns:
        Pattern key string if matched, None otherwise.
    """
    first, last, initial = _extract_name_parts(name)
    if not first or not last:
        return None

    if "@" not in email:
        return None

    local = email.split("@")[0].lower()

    for pattern_key in _PATTERN_LABELS:
        template = _PATTERN_LABELS[pattern_key]
        expected_local = (
            template
            .replace("{first}", first)
            .replace("{last}", last)
            .replace("{f}", initial)
        )
        if local == expected_local:
            return pattern_key

    return None


class EmailInferrer:
    """Infers email addresses for lead candidates using safe (no-API) methods.

    In SAFE mode:
    1. Searches extracted_text_span and source content for literal email addresses.
    2. Discovers the firm's email pattern from any known emails.
    3. Applies the pattern to infer the candidate's address.
    4. Falls back to domain-only if no pattern can be established.
    """

    def __init__(self, mode: str = "safe"):
        """Initialize the email inferrer.

        Args:
            mode: Inference mode. Currently only 'safe' is fully implemented.
        """
        self.mode = mode

    def infer_email(self, person: dict, firm_config: dict) -> dict:
        """Infer an email address for a person based on firm config and extracted content.

        Args:
            person: Candidate dict with at minimum name, extracted_text_span,
                    source_urls, and bio_snippet fields.
            firm_config: Firm configuration dict. May include firm_domain,
                         known_emails, and email_pattern fields.

        Returns:
            Dict with keys:
              - email_inferred (str or None)
              - email_confidence (float 0.0-1.0)
              - email_method (str): 'extracted_direct', 'pattern_inferred',
                                    'domain_only', or 'none'
              - email_domain (str or None)
        """
        name = person.get("name", "") or person.get("name_normalized", "") or ""
        first, last, initial = _extract_name_parts(name)

        domain = self._resolve_domain(person, firm_config)

        # --- Strategy 1: Direct email extraction from text ---
        direct_email = self._extract_direct_email(person)
        if direct_email:
            email_domain = direct_email.split("@")[-1] if "@" in direct_email else domain
            return {
                "email_inferred": direct_email,
                "email_confidence": 0.95,
                "email_method": "extracted_direct",
                "email_domain": email_domain,
            }

        # If we have no domain, we cannot infer further
        if not domain:
            return {
                "email_inferred": None,
                "email_confidence": 0.0,
                "email_method": "none",
                "email_domain": None,
            }

        # --- Strategy 2: Pattern inferred from known firm emails ---
        known_emails = firm_config.get("known_emails", []) or []
        discovered_pattern = self.discover_email_pattern(firm_config, known_emails)

        if discovered_pattern and first and last:
            inferred = _build_email(discovered_pattern, first, last, initial, domain)
            if inferred:
                return {
                    "email_inferred": inferred,
                    "email_confidence": 0.80,
                    "email_method": "pattern_inferred",
                    "email_domain": domain,
                }

        # --- Strategy 3: Try default pattern order with low confidence ---
        if first and last and domain:
            # Try first.last as lowest-effort guess
            guessed = _build_email("first.last", first, last, initial, domain)
            if guessed:
                return {
                    "email_inferred": None,  # Don't emit a guess without pattern confirmation
                    "email_confidence": 0.30,
                    "email_method": "domain_only",
                    "email_domain": domain,
                }

        # --- Strategy 4: Domain only ---
        if domain:
            return {
                "email_inferred": None,
                "email_confidence": 0.30,
                "email_method": "domain_only",
                "email_domain": domain,
            }

        return {
            "email_inferred": None,
            "email_confidence": 0.0,
            "email_method": "none",
            "email_domain": None,
        }

    def discover_email_pattern(self, firm_config: dict, known_emails: list) -> Optional[str]:
        """Discover the email naming convention used by a firm from known emails.

        Checks firm_config for a pre-configured pattern first, then tries to
        detect the pattern from any known email addresses.

        Args:
            firm_config: Firm configuration dict. May contain email_pattern key.
            known_emails: List of known email address strings for this firm.

        Returns:
            Pattern key string (e.g., 'first.last', 'flast') or None if
            no pattern can be detected.
        """
        # Check for pre-configured pattern in firm config
        configured_pattern = firm_config.get("email_pattern")
        if configured_pattern and configured_pattern in _PATTERN_LABELS:
            return configured_pattern

        if not known_emails:
            return None

        # Try to detect pattern from each known email
        # Use known_people in firm_config if available
        known_people = firm_config.get("known_people", []) or []

        pattern_votes: dict = {}

        for email in known_emails:
            if not isinstance(email, str) or "@" not in email:
                continue

            # Try to match against known people names
            matched = False
            for person in known_people:
                p_name = person.get("name", "") or ""
                p = _detect_pattern_from_email(email, p_name)
                if p:
                    pattern_votes[p] = pattern_votes.get(p, 0) + 1
                    matched = True
                    break

            # If no known_people context, try to infer from email structure
            if not matched:
                local = email.split("@")[0].lower()
                # Heuristics: dots suggest first.last or f.last
                if "." in local:
                    parts = local.split(".")
                    if len(parts) == 2:
                        if len(parts[0]) == 1:
                            pattern_votes["f.last"] = pattern_votes.get("f.last", 0) + 1
                        else:
                            pattern_votes["first.last"] = pattern_votes.get("first.last", 0) + 1
                elif "_" in local:
                    pattern_votes["first_last"] = pattern_votes.get("first_last", 0) + 1
                elif len(local) <= 8:
                    # Likely flast pattern
                    pattern_votes["flast"] = pattern_votes.get("flast", 0) + 1

        if not pattern_votes:
            return None

        # Return the most-voted pattern
        return max(pattern_votes, key=lambda k: pattern_votes[k])

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _extract_direct_email(self, person: dict) -> Optional[str]:
        """Search candidate text fields for a literal email address.

        Searches extracted_text_span, bio_snippet, and any source URL content
        stored in the candidate record.

        Args:
            person: Candidate dict.

        Returns:
            First found email string or None.
        """
        search_fields = [
            person.get("extracted_text_span", "") or "",
            person.get("bio_snippet", "") or "",
            person.get("contact_raw", "") or "",
        ]

        for field in search_fields:
            if not field:
                continue
            matches = _EMAIL_RE.findall(field)
            if matches:
                # Return the first plausible email
                for m in matches:
                    if self._is_plausible_email(m):
                        return m.lower()

        return None

    def _resolve_domain(self, person: dict, firm_config: dict) -> Optional[str]:
        """Resolve the email domain for a person from firm config or candidate data.

        Args:
            person: Candidate dict.
            firm_config: Firm configuration dict.

        Returns:
            Domain string (e.g., 'example.com') or None.
        """
        # Prefer explicit firm_domain in config
        domain = firm_config.get("firm_domain", "") or ""
        if domain:
            return domain.lower().strip()

        # Try to extract from any known email in firm_config
        known_emails = firm_config.get("known_emails", []) or []
        for email in known_emails:
            if isinstance(email, str) and "@" in email:
                return email.split("@")[-1].lower()

        # Try to extract from firm website URL
        website = firm_config.get("website", "") or firm_config.get("url", "") or ""
        if website:
            domain = self._domain_from_url(website)
            if domain:
                return domain

        # Try source_urls of the person
        source_urls = person.get("source_urls", []) or []
        if isinstance(source_urls, str):
            source_urls = [source_urls]
        for url in source_urls:
            if url and "linkedin" not in url.lower():
                domain = self._domain_from_url(url)
                if domain:
                    return domain

        return None

    def _domain_from_url(self, url: str) -> Optional[str]:
        """Extract a clean domain from a URL string.

        Args:
            url: URL string.

        Returns:
            Domain string or None.
        """
        if not url:
            return None
        # Strip scheme
        url = re.sub(r"^https?://", "", url, flags=re.IGNORECASE)
        url = re.sub(r"^www\.", "", url, flags=re.IGNORECASE)
        # Take only the host part
        domain = url.split("/")[0].split("?")[0].split("#")[0]
        # Strip port
        domain = domain.split(":")[0]
        if "." in domain and len(domain) > 3:
            return domain.lower()
        return None

    def _is_plausible_email(self, email: str) -> bool:
        """Check whether an email address looks plausible (not a test/placeholder).

        Args:
            email: Email string to validate.

        Returns:
            True if the email appears genuine.
        """
        if not email or "@" not in email:
            return False
        local, domain = email.rsplit("@", 1)
        if len(local) < 1 or len(domain) < 4:
            return False
        if "example.com" in domain or "test.com" in domain or "placeholder" in local:
            return False
        if not re.search(r"\.[a-z]{2,}", domain):
            return False
        return True
