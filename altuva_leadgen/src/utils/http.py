"""
Altuva Lead Intelligence Engine — HTTP Utility Module.

Provides a rate-limited requests.Session wrapper, retry logic with exponential
backoff, HTML/PDF fetchers, and URL validation helpers.
"""

import logging
import random
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .rate_limit import DomainRateLimiter, extract_domain_from_url, sleep_if_needed

# ---------------------------------------------------------------------------
# User-Agent rotation pool
# ---------------------------------------------------------------------------
USER_AGENTS: List[str] = [
    # Chrome on Windows
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    # Chrome on macOS
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    # Firefox on Windows
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) "
        "Gecko/20100101 Firefox/123.0"
    ),
    # Firefox on Linux
    (
        "Mozilla/5.0 (X11; Linux x86_64; rv:123.0) "
        "Gecko/20100101 Firefox/123.0"
    ),
    # Safari on macOS
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3_1) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) "
        "Version/17.3.1 Safari/605.1.15"
    ),
    # Edge on Windows
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36 Edg/122.0.0.0"
    ),
]

# ---------------------------------------------------------------------------
# Default request headers
# ---------------------------------------------------------------------------
DEFAULT_HEADERS: Dict[str, str] = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "application/pdf,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "DNT": "1",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
}

# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------
_HTTP_TIMEOUT_SECONDS: int = 30
_MAX_CONTENT_BYTES: int = 10 * 1024 * 1024  # 10 MB
_PDF_MAX_BYTES: int = 50 * 1024 * 1024       # 50 MB


def _random_user_agent() -> str:
    """Return a randomly selected User-Agent string."""
    return random.choice(USER_AGENTS)


def _build_session(max_retries: int = 3, backoff: float = 2.0) -> requests.Session:
    """
    Build a requests.Session with a urllib3 Retry adapter.

    The adapter handles connection errors and 5xx server errors at the transport
    layer. Application-level retries for 4xx or content issues are handled by
    get_with_retry().
    """
    session = requests.Session()
    retry_strategy = Retry(
        total=max_retries,
        backoff_factor=backoff,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "HEAD", "OPTIONS"],
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def is_valid_url(url: str) -> bool:
    """
    Return True if url is a well-formed HTTP or HTTPS URL with a non-empty host.

    Does not make any network requests.
    """
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urlparse(url.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


class RateLimitedSession:
    """
    A thin wrapper around requests.Session that enforces per-domain rate limits.

    Each GET or HEAD request automatically consumes a token from the shared
    DomainRateLimiter before sending the request. Rotates User-Agent headers
    on each request to reduce fingerprinting risk.

    Thread-safety: The underlying DomainRateLimiter is thread-safe; the
    requests.Session object is NOT thread-safe and should not be shared across
    threads without external locking.
    """

    def __init__(
        self,
        rate_limiter: Optional[DomainRateLimiter] = None,
        max_retries: int = 3,
        backoff: float = 2.0,
        timeout: int = _HTTP_TIMEOUT_SECONDS,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        """
        Initialize RateLimitedSession.

        Args:
            rate_limiter: Shared DomainRateLimiter. A new default instance is
                          created if not provided.
            max_retries: Max transport-level retries via urllib3.
            backoff: Backoff factor for urllib3 retry (seconds).
            timeout: Default request timeout in seconds.
            logger: Optional logger for debug/warning messages.
        """
        self._session = _build_session(max_retries=max_retries, backoff=backoff)
        self._rate_limiter = rate_limiter or DomainRateLimiter()
        self._timeout = timeout
        self._logger = logger or logging.getLogger(__name__)

    def get(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[int] = None,
        stream: bool = False,
        **kwargs,
    ) -> requests.Response:
        """
        Perform a rate-limited GET request.

        Rate limits are consumed per-domain before the request is sent. A random
        User-Agent is set on each call.

        Args:
            url: Target URL.
            headers: Optional additional headers (merged with defaults).
            timeout: Per-request timeout override.
            stream: If True, response body is not immediately downloaded.
            **kwargs: Additional kwargs passed to requests.Session.get().

        Returns:
            requests.Response object.

        Raises:
            requests.exceptions.RequestException on network errors.
        """
        domain = extract_domain_from_url(url)
        sleep_if_needed(domain, self._rate_limiter)

        merged_headers = dict(DEFAULT_HEADERS)
        merged_headers["User-Agent"] = _random_user_agent()
        if headers:
            merged_headers.update(headers)

        effective_timeout = timeout if timeout is not None else self._timeout
        return self._session.get(
            url,
            headers=merged_headers,
            timeout=effective_timeout,
            stream=stream,
            **kwargs,
        )

    def head(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> requests.Response:
        """
        Perform a rate-limited HEAD request.

        Args:
            url: Target URL.
            headers: Optional additional headers.
            timeout: Per-request timeout override.
            **kwargs: Additional kwargs passed to requests.Session.head().

        Returns:
            requests.Response object.
        """
        domain = extract_domain_from_url(url)
        sleep_if_needed(domain, self._rate_limiter)

        merged_headers = dict(DEFAULT_HEADERS)
        merged_headers["User-Agent"] = _random_user_agent()
        if headers:
            merged_headers.update(headers)

        effective_timeout = timeout if timeout is not None else self._timeout
        return self._session.head(
            url,
            headers=merged_headers,
            timeout=effective_timeout,
            **kwargs,
        )

    def close(self) -> None:
        """Close the underlying requests.Session."""
        self._session.close()

    def __enter__(self) -> "RateLimitedSession":
        return self

    def __exit__(self, *args) -> None:
        self.close()


def get_with_retry(
    url: str,
    session: RateLimitedSession,
    max_retries: int = 3,
    backoff: float = 2.0,
    timeout: int = _HTTP_TIMEOUT_SECONDS,
    logger: Optional[logging.Logger] = None,
) -> Optional[requests.Response]:
    """
    Perform a GET request with application-level exponential backoff retries.

    Retries on connection errors, timeouts, and HTTP 429/5xx responses.
    Respects the rate limiter embedded in the session (one additional token
    is consumed per retry attempt, as each retry calls session.get()).

    Args:
        url: Target URL.
        session: RateLimitedSession instance.
        max_retries: Maximum number of attempts (including the first).
        backoff: Base backoff time in seconds (doubled each retry).
        timeout: Request timeout per attempt.
        logger: Optional logger for warning messages.

    Returns:
        requests.Response on success, or None if all attempts failed.
    """
    _logger = logger or logging.getLogger(__name__)

    if not is_valid_url(url):
        _logger.warning("get_with_retry: invalid URL skipped: %s", url)
        return None

    last_exc: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            response = session.get(url, timeout=timeout)
            if response.status_code == 200:
                return response
            if response.status_code == 429:
                wait = backoff * (2 ** (attempt - 1))
                _logger.warning(
                    "HTTP 429 on %s (attempt %d/%d); sleeping %.1fs",
                    url, attempt, max_retries, wait,
                )
                time.sleep(wait)
                continue
            if response.status_code >= 500:
                wait = backoff * (2 ** (attempt - 1))
                _logger.warning(
                    "HTTP %d on %s (attempt %d/%d); sleeping %.1fs",
                    response.status_code, url, attempt, max_retries, wait,
                )
                time.sleep(wait)
                continue
            # 4xx other than 429 — not retryable
            _logger.warning(
                "HTTP %d on %s — not retrying",
                response.status_code, url,
            )
            return response
        except requests.exceptions.Timeout as exc:
            last_exc = exc
            wait = backoff * (2 ** (attempt - 1))
            _logger.warning(
                "Timeout on %s (attempt %d/%d); sleeping %.1fs",
                url, attempt, max_retries, wait,
            )
            time.sleep(wait)
        except requests.exceptions.ConnectionError as exc:
            last_exc = exc
            wait = backoff * (2 ** (attempt - 1))
            _logger.warning(
                "ConnectionError on %s (attempt %d/%d): %s; sleeping %.1fs",
                url, attempt, max_retries, exc, wait,
            )
            time.sleep(wait)
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            _logger.error("RequestException on %s: %s", url, exc)
            break  # Non-retriable

    _logger.error(
        "All %d attempts failed for %s. Last error: %s",
        max_retries, url, last_exc,
    )
    return None


def fetch_html(
    url: str,
    session: RateLimitedSession,
    max_retries: int = 3,
    backoff: float = 2.0,
    timeout: int = _HTTP_TIMEOUT_SECONDS,
    max_bytes: int = _MAX_CONTENT_BYTES,
    logger: Optional[logging.Logger] = None,
) -> Tuple[Optional[str], int, Optional[str], int]:
    """
    Fetch a URL and return the response body as a decoded string.

    Enforces a maximum content size limit. Detects encoding from the
    Content-Type header or falls back to chardet/UTF-8.

    Args:
        url: Target URL.
        session: RateLimitedSession instance.
        max_retries: Retry attempts.
        backoff: Backoff base in seconds.
        timeout: Per-attempt timeout.
        max_bytes: Maximum response body size in bytes.
        logger: Optional logger.

    Returns:
        Tuple of (html_str, status_code, content_type, bytes_len).
        html_str is None on failure. status_code is 0 on exception.
        content_type may be None if the header was absent.
        bytes_len is the number of raw bytes received (0 on failure).
    """
    _logger = logger or logging.getLogger(__name__)

    response = get_with_retry(
        url=url,
        session=session,
        max_retries=max_retries,
        backoff=backoff,
        timeout=timeout,
        logger=_logger,
    )

    if response is None:
        return (None, 0, None, 0)

    status_code = response.status_code
    content_type = response.headers.get("Content-Type")

    if status_code != 200:
        return (None, status_code, content_type, 0)

    # Check content size
    raw_bytes = response.content
    bytes_len = len(raw_bytes)

    if bytes_len > max_bytes:
        _logger.warning(
            "Content too large (%d bytes > limit %d) for %s; truncating",
            bytes_len, max_bytes, url,
        )
        raw_bytes = raw_bytes[:max_bytes]

    # Decode
    encoding = response.encoding or "utf-8"
    try:
        html_str = raw_bytes.decode(encoding, errors="replace")
    except (LookupError, UnicodeDecodeError):
        html_str = raw_bytes.decode("utf-8", errors="replace")

    return (html_str, status_code, content_type, bytes_len)


def fetch_pdf_bytes(
    url: str,
    session: RateLimitedSession,
    max_retries: int = 3,
    backoff: float = 2.0,
    timeout: int = 60,
    max_bytes: int = _PDF_MAX_BYTES,
    logger: Optional[logging.Logger] = None,
) -> Tuple[Optional[bytes], int]:
    """
    Fetch a URL and return the raw response bytes (for PDFs and binary content).

    Args:
        url: Target URL.
        session: RateLimitedSession instance.
        max_retries: Retry attempts.
        backoff: Backoff base in seconds.
        timeout: Per-attempt timeout (longer than HTML, default 60s).
        max_bytes: Maximum PDF size in bytes.
        logger: Optional logger.

    Returns:
        Tuple of (pdf_bytes, status_code).
        pdf_bytes is None on failure. status_code is 0 on exception.
    """
    _logger = logger or logging.getLogger(__name__)

    response = get_with_retry(
        url=url,
        session=session,
        max_retries=max_retries,
        backoff=backoff,
        timeout=timeout,
        logger=_logger,
    )

    if response is None:
        return (None, 0)

    status_code = response.status_code

    if status_code != 200:
        return (None, status_code)

    raw_bytes = response.content
    bytes_len = len(raw_bytes)

    if bytes_len > max_bytes:
        _logger.warning(
            "PDF too large (%d bytes > limit %d) for %s; truncating",
            bytes_len, max_bytes, url,
        )
        raw_bytes = raw_bytes[:max_bytes]

    return (raw_bytes, status_code)
