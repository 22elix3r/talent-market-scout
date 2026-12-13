"""JobsProvider protocol, provider error taxonomy and circuit breaker."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Protocol

from scout.contracts.provider import ProviderContract, SearchPageResult


class ProviderError(Exception):
    """Base structured provider error."""

    def __init__(
        self,
        error_code: str,
        message: str,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


class ProviderAuthError(ProviderError):
    """Non-retryable credential failure (401/403)."""

    def __init__(self, message: str = "Jobs provider authentication failed.") -> None:
        super().__init__(error_code="provider_auth_failed", message=message, retryable=False)


class ProviderRateLimitError(ProviderError):
    """Retryable HTTP 429 rate-limit failure."""

    def __init__(
        self,
        message: str = "Jobs provider rate limit exceeded.",
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(
            error_code="provider_rate_limited",
            message=message,
            retryable=True,
            retry_after_seconds=retry_after_seconds,
        )


class ProviderQuotaExceededError(ProviderError):
    """Non-retryable daily/monthly quota exhaustion reported by a jobs provider."""

    def __init__(
        self,
        message: str = "Jobs provider quota limit exhausted.",
        retry_after_seconds: float | None = None,
        quota_telemetry: dict[str, object] | None = None,
    ) -> None:
        super().__init__(
            error_code="provider_quota_exceeded",
            message=message,
            retryable=False,
            retry_after_seconds=retry_after_seconds,
        )
        self.quota_telemetry = dict(quota_telemetry or {})


class ProviderOutageError(ProviderError):
    """Retryable timeout, connection error, or 5xx provider outage."""

    def __init__(self, message: str = "Jobs provider is temporarily unavailable.") -> None:
        super().__init__(error_code="provider_outage", message=message, retryable=True)


class ProviderCircuitOpenError(ProviderError):
    """Raised when consecutive failures trip the provider circuit breaker."""

    def __init__(self, retry_after_seconds: float) -> None:
        super().__init__(
            error_code="provider_circuit_open",
            message=(
                "Jobs provider circuit breaker is open after repeated transient failures. "
                "Wait briefly before retrying."
            ),
            retryable=True,
            retry_after_seconds=retry_after_seconds,
        )


class CircuitBreaker:
    """Simple consecutive-failure circuit breaker protecting live provider calls."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._consecutive_failures = 0
        self._opened_until: float | None = None

    def before_call(self) -> None:
        if self._opened_until is None:
            return
        remaining = self._opened_until - time.monotonic()
        if remaining > 0:
            raise ProviderCircuitOpenError(retry_after_seconds=round(remaining, 1))
        self._opened_until = None
        self._consecutive_failures = 0

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._opened_until = None

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.failure_threshold:
            self._opened_until = time.monotonic() + self.cooldown_seconds

    @property
    def is_open(self) -> bool:
        return self._opened_until is not None and time.monotonic() < self._opened_until


class JobsProvider(Protocol):
    """Interface implemented by Live (Adzuna, Headcount Labs) and Fixture jobs providers."""

    @property
    def contract(self) -> ProviderContract: ...

    async def search_page(
        self,
        country: str,
        query: str,
        location: str,
        max_days_old: int,
        page: int,
        page_size: int,
        query_fingerprint: str,
        cursor: str | None = None,
        as_of: datetime | None = None,
    ) -> SearchPageResult: ...
