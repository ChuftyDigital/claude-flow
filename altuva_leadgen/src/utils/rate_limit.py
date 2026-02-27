"""
Altuva Lead Intelligence Engine — Rate Limiting Utilities.

Provides a TokenBucket implementation and a per-domain rate limiter that
enforces configurable request rates without external dependencies.
"""

import threading
import time
from typing import Dict, Optional
from urllib.parse import urlparse


# ---------------------------------------------------------------------------
# Rate limit profiles (requests per second)
# ---------------------------------------------------------------------------
RATE_LIMITS: Dict[str, float] = {
    # Search engines
    "duckduckgo": 0.5,            # 1 req / 2 sec — conservative to avoid blocks
    "google": 0.2,                # 1 req / 5 sec — very conservative
    "bing": 0.3,                  # 1 req / ~3 sec

    # Regulatory / exchange filings
    "sec.gov": 10.0,              # EDGAR documented limit: 10 req/sec
    "efts.sec.gov": 10.0,
    "data.sec.gov": 10.0,
    "hkexnews.hk": 1.0,          # HKEX — 1 req/sec
    "hkex.com.hk": 1.0,
    "kind.krx.co.kr": 0.5,       # KRX KIND — 1 req / 2 sec
    "dart.fss.or.kr": 1.0,       # DART FSS — 1 req/sec
    "opendart.fss.or.kr": 1.0,

    # General company sites
    "default": 0.5,              # 1 req / 2 sec for unknown domains
}


class TokenBucket:
    """
    Standard token bucket rate limiter.

    Tokens are replenished at a constant rate (tokens per second). Each request
    consumes one token. If no token is available, the caller blocks until one
    becomes available.

    Thread-safe via a reentrant lock.
    """

    def __init__(self, rate: float, capacity: Optional[float] = None) -> None:
        """
        Initialize the TokenBucket.

        Args:
            rate: Token replenishment rate in tokens per second. Must be > 0.
            capacity: Maximum number of tokens the bucket can hold. Defaults to
                      max(1, rate * 2) to allow a small burst.
        """
        if rate <= 0:
            raise ValueError(f"rate must be positive, got {rate}")
        self._rate = rate
        self._capacity = capacity if capacity is not None else max(1.0, rate * 2.0)
        self._tokens = self._capacity
        self._last_refill: float = time.monotonic()
        self._lock = threading.RLock()

    def _refill(self) -> None:
        """Replenish tokens based on elapsed time since last refill."""
        now = time.monotonic()
        elapsed = now - self._last_refill
        added = elapsed * self._rate
        self._tokens = min(self._capacity, self._tokens + added)
        self._last_refill = now

    def consume(self, tokens: float = 1.0) -> float:
        """
        Consume one or more tokens, blocking until they are available.

        Args:
            tokens: Number of tokens to consume. Defaults to 1.

        Returns:
            The actual wall-clock time (seconds) spent waiting.
        """
        wait_start = time.monotonic()
        with self._lock:
            self._refill()
            deficit = tokens - self._tokens
            if deficit > 0:
                # Must wait for deficit / rate seconds
                wait_time = deficit / self._rate
                time.sleep(wait_time)
                self._refill()
            self._tokens -= tokens
        return max(0.0, time.monotonic() - wait_start)

    def try_consume(self, tokens: float = 1.0) -> bool:
        """
        Attempt to consume tokens without blocking.

        Returns:
            True if tokens were consumed successfully; False if insufficient tokens.
        """
        with self._lock:
            self._refill()
            if self._tokens >= tokens:
                self._tokens -= tokens
                return True
            return False

    @property
    def available(self) -> float:
        """Return current available token count (approximate, not thread-safe read)."""
        with self._lock:
            self._refill()
            return self._tokens

    @property
    def rate(self) -> float:
        """Replenishment rate in tokens per second."""
        return self._rate


class DomainRateLimiter:
    """
    Per-domain rate limiter backed by TokenBucket instances.

    Maps domain strings to individual TokenBucket instances. Unknown domains
    receive the "default" rate from RATE_LIMITS. Thread-safe.
    """

    def __init__(self, rate_limits: Optional[Dict[str, float]] = None) -> None:
        """
        Initialize the DomainRateLimiter.

        Args:
            rate_limits: Optional override dict mapping domain → rate (req/sec).
                         If not provided, the module-level RATE_LIMITS dict is used.
        """
        self._limits = rate_limits if rate_limits is not None else dict(RATE_LIMITS)
        self._buckets: Dict[str, TokenBucket] = {}
        self._lock = threading.RLock()

    def _get_rate_for_domain(self, domain: str) -> float:
        """
        Resolve the rate for a given domain.

        Checks exact match first, then suffix matches (e.g. "sec.gov" matches
        "efts.sec.gov"), then falls back to "default".
        """
        domain = domain.lower()
        if domain in self._limits:
            return self._limits[domain]

        # Try suffix match (longest match wins)
        best_match: Optional[str] = None
        for key in self._limits:
            if key == "default":
                continue
            if domain.endswith(key) or domain.endswith("." + key):
                if best_match is None or len(key) > len(best_match):
                    best_match = key

        if best_match:
            return self._limits[best_match]

        return self._limits.get("default", 0.5)

    def _get_bucket(self, domain: str) -> TokenBucket:
        """Get or create a TokenBucket for the given domain."""
        with self._lock:
            if domain not in self._buckets:
                rate = self._get_rate_for_domain(domain)
                self._buckets[domain] = TokenBucket(rate)
            return self._buckets[domain]

    def consume(self, domain: str) -> float:
        """
        Consume one token for the given domain, blocking if necessary.

        Args:
            domain: The domain string (e.g. "sec.gov", "duckduckgo.com").

        Returns:
            Seconds waited (0.0 if no wait was needed).
        """
        bucket = self._get_bucket(domain)
        return bucket.consume()

    def try_consume(self, domain: str) -> bool:
        """
        Non-blocking attempt to consume a token for the given domain.

        Returns:
            True if a token was available and consumed; False otherwise.
        """
        bucket = self._get_bucket(domain)
        return bucket.try_consume()

    def set_rate(self, domain: str, rate: float) -> None:
        """
        Update the rate for a domain, replacing any existing bucket.

        Args:
            domain: Domain string.
            rate: New rate in requests per second.
        """
        with self._lock:
            self._limits[domain] = rate
            self._buckets[domain] = TokenBucket(rate)

    def available_tokens(self, domain: str) -> float:
        """Return approximate available tokens for a domain."""
        return self._get_bucket(domain).available


def extract_domain_from_url(url: str) -> str:
    """
    Extract the bare domain from a URL string for rate limiting purposes.

    Strips scheme, www. prefix, and port. Returns "unknown" on parse failure.
    """
    try:
        parsed = urlparse(url)
        netloc = parsed.netloc.lower()
        # Strip port
        if ":" in netloc:
            netloc = netloc.split(":")[0]
        # Strip www.
        if netloc.startswith("www."):
            netloc = netloc[4:]
        return netloc if netloc else "unknown"
    except Exception:
        return "unknown"


def sleep_if_needed(domain: str, limiter: DomainRateLimiter) -> float:
    """
    Consume one token from the limiter for the given domain, blocking if needed.

    This is the primary entry point for callers that hold a DomainRateLimiter
    and want to enforce rate limits before making a request.

    Args:
        domain: The domain to rate-limit against (e.g. "sec.gov").
        limiter: The shared DomainRateLimiter instance.

    Returns:
        Seconds actually waited (informational).
    """
    return limiter.consume(domain)
