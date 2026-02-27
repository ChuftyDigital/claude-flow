"""
Altuva Lead Intelligence Engine — Logging Utility Module.

Provides a standardized logger factory and a PipelineLogger context manager
for structured, per-firm extraction telemetry.
"""

import logging
import sys
import time
from contextlib import contextmanager
from typing import Any, Dict, Generator, Optional

from ..config import LOG_FORMAT, LOG_LEVEL


def setup_logger(
    name: str,
    log_file: Optional[str] = None,
    level: int = LOG_LEVEL,
) -> logging.Logger:
    """
    Create and configure a named logger.

    Adds a StreamHandler (stderr) by default. If log_file is provided, also
    adds a FileHandler. Both handlers use the project-standard LOG_FORMAT.
    Prevents duplicate handlers if called multiple times with the same name.

    Args:
        name: Logger name (typically __name__ of the calling module).
        log_file: Optional file path for log output. Created/appended automatically.
        level: Logging level (default: LOG_LEVEL from config).

    Returns:
        Configured logging.Logger instance.
    """
    logger = logging.getLogger(name)

    # Avoid duplicate handlers on repeated calls
    if logger.handlers:
        return logger

    logger.setLevel(level)
    formatter = logging.Formatter(LOG_FORMAT)

    # Stream handler → stderr
    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    # Optional file handler
    if log_file:
        try:
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except OSError as exc:
            logger.warning("Could not open log file %s: %s", log_file, exc)

    logger.propagate = False
    return logger


class PipelineLogger:
    """
    Structured logger for the per-firm extraction pipeline.

    Records start/end timing and counts for each firm run, emitting structured
    log lines that can be parsed for monitoring.

    Usage as context manager:
        with PipelineLogger(firm_name="KKR", logger=logger) as pl:
            ...
            pl.log_source_fetch(url, status=200, bytes_len=4096)
            pl.log_extraction(count=12)
            pl.log_kept(count=5)
        # On exit, logs summary stats automatically.

    Usage as standalone object:
        pl = PipelineLogger(firm_name="KKR", logger=logger)
        pl.log_firm_start()
        ...
        pl.log_firm_end({"sources_fetched": 3, "candidates": 12, "kept": 5})
    """

    def __init__(self, firm_name: str, logger: Optional[logging.Logger] = None) -> None:
        """
        Initialize PipelineLogger.

        Args:
            firm_name: Human-readable firm name for log messages.
            logger: Logger instance to use. If None, creates one named
                    "altuva.pipeline".
        """
        self.firm_name = firm_name
        self.logger = logger or setup_logger("altuva.pipeline")
        self._start_time: Optional[float] = None
        self._stats: Dict[str, Any] = {
            "sources_fetched": 0,
            "sources_failed": 0,
            "total_bytes": 0,
            "candidates_extracted": 0,
            "candidates_kept": 0,
        }

    def __enter__(self) -> "PipelineLogger":
        self.log_firm_start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.log_firm_end(self._stats)

    def log_firm_start(self) -> None:
        """Log the start of processing for a firm."""
        self._start_time = time.monotonic()
        self.logger.info(
            "[FIRM_START] firm=%s",
            self.firm_name,
        )

    def log_firm_end(self, stats_dict: Dict[str, Any]) -> None:
        """
        Log the end of processing for a firm with summary statistics.

        Args:
            stats_dict: Dict of stats to include in the log message.
        """
        elapsed = 0.0
        if self._start_time is not None:
            elapsed = time.monotonic() - self._start_time

        merged = {**self._stats, **stats_dict, "elapsed_seconds": round(elapsed, 2)}
        stats_str = " ".join(f"{k}={v}" for k, v in merged.items())
        self.logger.info(
            "[FIRM_END] firm=%s %s",
            self.firm_name,
            stats_str,
        )

    def log_source_fetch(
        self,
        url: str,
        status: int,
        bytes_len: int = 0,
        source_type: str = "",
    ) -> None:
        """
        Log a single source fetch attempt.

        Args:
            url: The URL that was fetched.
            status: HTTP status code (use 0 for non-HTTP errors).
            bytes_len: Number of bytes received.
            source_type: Optional label (e.g. "sec_edgar", "company_site").
        """
        if 200 <= status < 400:
            self._stats["sources_fetched"] += 1
            self._stats["total_bytes"] += bytes_len
            self.logger.debug(
                "[SOURCE_OK] firm=%s url=%s status=%d bytes=%d type=%s",
                self.firm_name,
                url,
                status,
                bytes_len,
                source_type,
            )
        else:
            self._stats["sources_failed"] += 1
            self.logger.warning(
                "[SOURCE_FAIL] firm=%s url=%s status=%d type=%s",
                self.firm_name,
                url,
                status,
                source_type,
            )

    def log_extraction(self, firm: str = "", count: int = 0) -> None:
        """
        Log the number of candidates extracted from a source.

        Args:
            firm: Firm name (uses self.firm_name if empty).
            count: Number of raw candidates extracted.
        """
        firm = firm or self.firm_name
        self._stats["candidates_extracted"] += count
        self.logger.info(
            "[EXTRACTED] firm=%s candidates=%d",
            firm,
            count,
        )

    def log_kept(self, firm: str = "", count: int = 0) -> None:
        """
        Log the number of candidates retained after scoring/filtering.

        Args:
            firm: Firm name (uses self.firm_name if empty).
            count: Number of candidates kept.
        """
        firm = firm or self.firm_name
        self._stats["candidates_kept"] += count
        self.logger.info(
            "[KEPT] firm=%s kept=%d",
            firm,
            count,
        )

    def log_warning(self, message: str, **kwargs: Any) -> None:
        """Emit a warning log line with optional keyword context."""
        context_str = " ".join(f"{k}={v}" for k, v in kwargs.items())
        self.logger.warning(
            "[WARN] firm=%s %s %s",
            self.firm_name,
            message,
            context_str,
        )

    def log_error(self, message: str, exc: Optional[Exception] = None, **kwargs: Any) -> None:
        """Emit an error log line with optional exception and keyword context."""
        context_str = " ".join(f"{k}={v}" for k, v in kwargs.items())
        if exc:
            self.logger.error(
                "[ERROR] firm=%s %s %s",
                self.firm_name,
                message,
                context_str,
                exc_info=exc,
            )
        else:
            self.logger.error(
                "[ERROR] firm=%s %s %s",
                self.firm_name,
                message,
                context_str,
            )

    @property
    def stats(self) -> Dict[str, Any]:
        """Return a copy of the current stats dict."""
        return dict(self._stats)


@contextmanager
def firm_pipeline_context(
    firm_name: str,
    logger: Optional[logging.Logger] = None,
) -> Generator[PipelineLogger, None, None]:
    """
    Context manager that creates and manages a PipelineLogger for a firm.

    Equivalent to using PipelineLogger as a context manager directly, but
    provides a more descriptive entry point for pipeline code.

    Args:
        firm_name: Human-readable firm name.
        logger: Optional logger; a default is created if not provided.

    Yields:
        PipelineLogger instance.
    """
    pl = PipelineLogger(firm_name=firm_name, logger=logger)
    pl.log_firm_start()
    try:
        yield pl
    finally:
        pl.log_firm_end(pl.stats)
