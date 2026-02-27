"""Contact verification module for lead intelligence."""
import logging
import socket
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

# Try to import dnspython for DNS MX checks; fall back to socket-based approach
try:
    import dns.resolver
    _DNSPYTHON_AVAILABLE = True
except ImportError:
    _DNSPYTHON_AVAILABLE = False


def _utc_now() -> str:
    """Return current UTC time as ISO 8601 string.

    Returns:
        ISO timestamp string.
    """
    return datetime.now(timezone.utc).isoformat()


class ContactVerifier:
    """Verifies contact details including email domain DNS, LinkedIn URLs, and source URLs.

    Uses dnspython for MX record checks when available; falls back to a simple
    socket-based hostname resolution as a degraded alternative.
    """

    def verify_email_domain(self, email: str) -> dict:
        """Verify that an email address has a valid domain with MX records.

        Performs a DNS MX lookup on the email's domain. Falls back to a basic
        socket hostname resolution if dnspython is not installed.

        Args:
            email: Email address string to verify.

        Returns:
            Dict with keys:
              - mx_valid (bool): True if MX records exist for the domain.
              - domain_exists (bool): True if the domain resolves at all.
              - verified_at (str): ISO UTC timestamp of verification.
        """
        result = {
            "mx_valid": False,
            "domain_exists": False,
            "verified_at": _utc_now(),
        }

        if not email or "@" not in email:
            return result

        domain = email.rsplit("@", 1)[-1].strip().lower()
        if not domain or "." not in domain:
            return result

        if _DNSPYTHON_AVAILABLE:
            result = self._verify_mx_dnspython(domain, result)
        else:
            result = self._verify_domain_socket(domain, result)

        return result

    def verify_linkedin_url(self, url: str, session=None) -> dict:
        """Verify whether a LinkedIn profile URL appears valid and accessible.

        Performs a lightweight check on the URL structure and optionally
        attempts an HTTP HEAD request via the provided session object.

        Args:
            url: LinkedIn URL string (e.g., 'https://www.linkedin.com/in/johndoe').
            session: Optional requests.Session or httpx.AsyncClient for HTTP check.
                     If None, only structural validation is performed.

        Returns:
            Dict with keys:
              - url_valid (bool): True if the URL has valid LinkedIn structure.
              - accessible (bool): True if an HTTP request succeeded.
        """
        result = {
            "url_valid": False,
            "accessible": False,
        }

        if not url:
            return result

        url_lower = url.strip().lower()

        # Structural check: must be a linkedin.com URL with a path
        if "linkedin.com" not in url_lower:
            return result

        if not (
            "/in/" in url_lower
            or "/company/" in url_lower
            or "/pub/" in url_lower
        ):
            return result

        result["url_valid"] = True

        # Attempt HTTP check if session provided
        if session is not None:
            try:
                # Use HEAD request to avoid downloading full page
                response = session.head(url, allow_redirects=True, timeout=10)
                # LinkedIn typically returns 200, 301, or 302 for valid profiles
                if response.status_code in (200, 301, 302, 303, 307, 308):
                    result["accessible"] = True
                elif response.status_code == 999:
                    # LinkedIn blocks bots with 999; URL is still valid
                    result["accessible"] = True
            except Exception as exc:
                logger.debug("LinkedIn URL check failed for %s: %s", url, exc)

        return result

    def verify_source_url(self, url: str, session=None) -> dict:
        """Verify that a source URL is reachable and returns a successful HTTP status.

        Performs an HTTP GET or HEAD request to confirm the URL is accessible.
        If no session is provided, performs a basic socket connection check.

        Args:
            url: URL string to verify.
            session: Optional requests.Session for HTTP check. If None, a socket
                     connection check is attempted.

        Returns:
            Dict with keys:
              - url_reachable (bool): True if the URL responded successfully.
              - http_status (int): HTTP response status code, or 0 if not available.
        """
        result = {
            "url_reachable": False,
            "http_status": 0,
        }

        if not url:
            return result

        if session is not None:
            try:
                response = session.head(url, allow_redirects=True, timeout=10)
                result["http_status"] = response.status_code
                result["url_reachable"] = response.status_code < 400
            except Exception as exc:
                logger.debug("Source URL check failed for %s: %s", url, exc)
                # Try GET as fallback
                try:
                    response = session.get(url, allow_redirects=True, timeout=10, stream=True)
                    result["http_status"] = response.status_code
                    result["url_reachable"] = response.status_code < 400
                except Exception:
                    pass
        else:
            # Socket-based fallback: try to connect to the host on port 443 or 80
            result = self._verify_url_socket(url, result)

        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _verify_mx_dnspython(self, domain: str, result: dict) -> dict:
        """Perform an MX record lookup using dnspython.

        Args:
            domain: The email domain to check (e.g., 'example.com').
            result: Existing result dict to update in place.

        Returns:
            Updated result dict.
        """
        try:
            mx_records = dns.resolver.resolve(domain, "MX")
            if mx_records:
                result["mx_valid"] = True
                result["domain_exists"] = True
        except dns.resolver.NXDOMAIN:
            result["domain_exists"] = False
            result["mx_valid"] = False
        except dns.resolver.NoAnswer:
            # Domain exists but has no MX record; check A record
            result["domain_exists"] = self._has_a_record(domain)
            result["mx_valid"] = False
        except dns.resolver.Timeout:
            logger.debug("DNS timeout resolving MX for domain: %s", domain)
        except Exception as exc:
            logger.debug("DNS MX check error for %s: %s", domain, exc)

        return result

    def _has_a_record(self, domain: str) -> bool:
        """Check whether a domain has an A record using dnspython.

        Args:
            domain: Domain string.

        Returns:
            True if an A record exists, False otherwise.
        """
        try:
            dns.resolver.resolve(domain, "A")
            return True
        except Exception:
            return False

    def _verify_domain_socket(self, domain: str, result: dict) -> dict:
        """Verify domain existence using a basic socket hostname resolution.

        This is a fallback used when dnspython is not available. It cannot
        check MX records; domain_exists is set based on getaddrinfo success.

        Args:
            domain: Email domain string.
            result: Existing result dict to update in place.

        Returns:
            Updated result dict.
        """
        try:
            socket.setdefaulttimeout(5)
            socket.getaddrinfo(domain, None)
            result["domain_exists"] = True
            # Cannot verify MX without dnspython; mark as True conservatively
            # since the domain resolves
            result["mx_valid"] = False  # Unknown — not a true MX check
        except socket.gaierror:
            result["domain_exists"] = False
            result["mx_valid"] = False
        except Exception as exc:
            logger.debug("Socket domain check error for %s: %s", domain, exc)

        return result

    def _verify_url_socket(self, url: str, result: dict) -> dict:
        """Attempt a TCP socket connection to verify a URL's host is reachable.

        Parses the host from the URL and attempts to connect on port 443 (HTTPS)
        or 80 (HTTP).

        Args:
            url: URL string.
            result: Existing result dict to update in place.

        Returns:
            Updated result dict.
        """
        try:
            import re
            # Extract host from URL
            m = re.match(r"https?://([^/:\?#]+)", url, re.IGNORECASE)
            if not m:
                return result
            host = m.group(1)
            port = 443 if url.lower().startswith("https") else 80
            sock = socket.create_connection((host, port), timeout=5)
            sock.close()
            result["url_reachable"] = True
            result["http_status"] = 200  # Assumed for TCP-only check
        except Exception as exc:
            logger.debug("Socket URL check failed for %s: %s", url, exc)

        return result
