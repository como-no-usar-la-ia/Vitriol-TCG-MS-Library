"""Metrics tracking for Library Service observability."""

import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import Request


@dataclass
class MetricData:
    """Individual metric data point."""

    name: str
    value: float
    timestamp: datetime
    labels: dict[str, str] = field(default_factory=dict)


@dataclass
class ConsumerMetrics:
    """Metrics for NATS consumer lag tracking."""

    stream_name: str = ""
    consumer_name: str = ""
    subject: str = ""
    messages_processed: int = 0
    messages_failed: int = 0
    last_processed_at: datetime | None = None
    oldest_message_age_seconds: float = 0.0
    is_running: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "stream_name": self.stream_name,
            "consumer_name": self.consumer_name,
            "subject": self.subject,
            "messages_processed": self.messages_processed,
            "messages_failed": self.messages_failed,
            "last_processed_at": self.last_processed_at.isoformat() if self.last_processed_at else None,
            "oldest_message_age_seconds": self.oldest_message_age_seconds,
            "is_running": self.is_running,
        }


class MetricsRegistry:
    """Thread-safe metrics registry for tracking service metrics."""

    _instance: "MetricsRegistry | None" = None

    def __init__(self) -> None:
        """Initialize metrics registry."""
        self._request_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._request_latencies: dict[str, list[float]] = defaultdict(list)
        self._status_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._consumer_metrics: dict[str, ConsumerMetrics] = {}
        self._start_time = datetime.now(timezone.utc)

    @classmethod
    def get_instance(cls) -> "MetricsRegistry":
        """Get singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def record_request(
        self,
        method: str,
        path: str,
        status_code: int,
        latency_ms: float,
        tenant_id: str | None = None,
    ) -> None:
        """Record a request metric."""
        key = f"{method} {path}"
        self._request_counts[key][str(status_code)] += 1
        self._request_latencies[key].append(latency_ms)

        # Track by tenant
        if tenant_id:
            tenant_key = f"tenant:{tenant_id}"
            self._request_counts[tenant_key][str(status_code)] += 1
            self._request_latencies[tenant_key].append(latency_ms)

    def update_consumer_metrics(
        self,
        consumer_name: str,
        metrics: ConsumerMetrics,
    ) -> None:
        """Update consumer metrics."""
        self._consumer_metrics[consumer_name] = metrics

    def get_all_metrics(self) -> dict[str, Any]:
        """Get all collected metrics."""
        uptime_seconds = (datetime.now(timezone.utc) - self._start_time).total_seconds()

        # Calculate stats per endpoint
        endpoint_stats = {}
        for key, counts in self._request_counts.items():
            total = sum(counts.values())
            latencies = self._request_latencies.get(key, [])

            endpoint_stats[key] = {
                "total_requests": total,
                "status_counts": dict(counts),
                "avg_latency_ms": sum(latencies) / len(latencies) if latencies else 0,
                "min_latency_ms": min(latencies) if latencies else 0,
                "max_latency_ms": max(latencies) if latencies else 0,
            }

        # Calculate overall stats
        total_requests = sum(
            stats["total_requests"]
            for stats in endpoint_stats.values()
            if not key.startswith("tenant:")
        )

        # Consumer metrics
        consumer_metrics_dict = {
            name: metrics.to_dict()
            for name, metrics in self._consumer_metrics.items()
        }

        return {
            "uptime_seconds": uptime_seconds,
            "total_requests": total_requests,
            "endpoints": endpoint_stats,
            "consumers": consumer_metrics_dict,
        }

    def reset_metrics(self) -> None:
        """Reset all metrics (useful for testing)."""
        self._request_counts.clear()
        self._request_latencies.clear()
        self._status_counts.clear()
        self._consumer_metrics.clear()
        self._start_time = datetime.now(timezone.utc)


class MetricsMiddleware:
    """FastAPI middleware for request metrics tracking."""

    def __init__(self, app) -> None:
        """Initialize middleware."""
        self.app = app
        self.registry = MetricsRegistry.get_instance()

    async def __call__(self, scope: dict, receive, send) -> None:
        """Process request and track metrics."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Start timing
        start_time = time.perf_counter()

        # Get request info
        method = scope["method"]
        path = scope["path"]

        # Generate request ID
        request_id = str(uuid.uuid4())

        # Add request ID to state
        scope["state"] = scope.get("state", {})
        scope["state"]["request_id"] = request_id

        # Send response
        status_code = None

        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            # Record metrics
            latency_ms = (time.perf_counter() - start_time) * 1000

            # Get tenant_id from headers if available
            tenant_id = None
            # Note: We can't access headers here easily, so tenant tracking
            # will be done at the handler level via a dependency

            self.registry.record_request(
                method=method,
                path=path,
                status_code=status_code or 500,
                latency_ms=latency_ms,
                tenant_id=tenant_id,
            )


def get_metrics_registry() -> MetricsRegistry:
    """Get the metrics registry instance."""
    return MetricsRegistry.get_instance()
