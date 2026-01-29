"""Rate limiting middleware for Library Service."""

import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any

from fastapi import HTTPException, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware


@dataclass
class RateLimitConfig:
    """Rate limit configuration."""

    requests_per_minute: int = 60
    requests_per_hour: int = 1000
    burst_allowance: int = 10  # Allow __REDACTADO_INTERNAL_API_SECRET__ bursts


@dataclass
class RateLimitState:
    """Rate limit state for a tenant."""

    window_start: datetime
    request_count: int
    burst_count: int

    def is_expired(self, window_duration: timedelta) -> bool:
        """Check if the rate limit window has expired."""
        return datetime.now(timezone.utc) - self.window_start > window_duration


class RateLimiter:
    """In-memory rate limiter using sliding window algorithm."""

    _instance: "RateLimiter | None" = None

    def __init__(self) -> None:
        """Initialize rate limiter."""
        self._states: dict[str, RateLimitState] = {}
        self._config: dict[str, RateLimitConfig] = {}
        # Set default config only if not already set
        if "default" not in self._config:
            self._config["default"] = RateLimitConfig()

    @classmethod
    def get_instance(cls) -> "RateLimiter":
        """Get singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def get_instance(cls) -> "RateLimiter":
        """Get singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def check_rate_limit(
        self,
        tenant_id: str,
        config: RateLimitConfig | None = None,
    ) -> tuple[bool, dict[str, Any]]:
        """Check if request is within rate limit.

        Returns:
            Tuple of (allowed, rate_limit_info)
        """
        config = config or self._config.get(tenant_id) or self._config["default"]
        now = datetime.now(timezone.utc)

        # Get or create state
        state = self._states.get(tenant_id)

        # Reset window if expired
        window_duration = timedelta(minutes=1)
        if state is None or state.is_expired(window_duration):
            state = RateLimitState(
                window_start=now,
                request_count=0,
                burst_count=0,
            )
            self._states[tenant_id] = state

        # Check limits
        remaining = max(0, config.requests_per_minute - state.request_count)
        reset_at = state.window_start + window_duration

        # Allow if under limit
        if state.request_count < config.requests_per_minute:
            state.request_count += 1
            return True, {
                "limit": config.requests_per_minute,
                "remaining": remaining - 1,
                "reset_at": reset_at.isoformat(),
                "retry_after": None,
            }

        # Check burst allowance
        if state.burst_count < config.burst_allowance:
            state.burst_count += 1
            return True, {
                "limit": config.requests_per_minute,
                "remaining": 0,
                "reset_at": reset_at.isoformat(),
                "retry_after": None,
            }

        # Rate limited
        retry_after = int((reset_at - now).total_seconds()) + 1
        return False, {
            "limit": config.requests_per_minute,
            "remaining": 0,
            "reset_at": reset_at.isoformat(),
            "retry_after": retry_after,
        }

    def set_tenant_config(self, tenant_id: str, config: RateLimitConfig) -> None:
        """Set custom rate limit config for a tenant."""
        self._config[tenant_id] = config

    def reset_tenant(self, tenant_id: str) -> None:
        """Reset rate limit state for a tenant (useful for testing)."""
        self._states.pop(tenant_id, None)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Rate limiting middleware for FastAPI."""

    def __init__(self, app, default_limit: int = 60) -> None:
        """Initialize middleware.

        Args:
            app: FastAPI application
            default_limit: Default requests per minute limit
        """
        super().__init__(app)
        self.limiter = RateLimiter.get_instance()
        self.default_config = RateLimitConfig(requests_per_minute=default_limit)

    async def dispatch(self, request: Request, call_next) -> Response:
        """Process request with rate limiting."""
        # Skip rate limiting for health and metrics endpoints
        if request.url.path in ["/health", "/metrics", "/docs", "/redoc", "/openapi.json"]:
            return await call_next(request)

        # Get tenant_id from headers
        tenant_id = request.headers.get("X-Tenant-ID", "default")

        # Check rate limit
        allowed, info = self.limiter.check_rate_limit(tenant_id)

        # Add rate limit headers
        headers = {
            "X-RateLimit-Limit": str(info["limit"]),
            "X-RateLimit-Remaining": str(info["remaining"]),
            "X-RateLimit-Reset": info["reset_at"],
        }

        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={
                    **headers,
                    "Retry-After": str(info["retry_after"]),
                },
            )

        response = await call_next(request)

        # Add headers to response
        for key, value in headers.items():
            response.headers[key] = value

        return response


def get_rate_limiter() -> RateLimiter:
    """Get the rate limiter instance."""
    return RateLimiter.get_instance()
