"""Metrics tracking for Library Service observability.

This module contains:
1. Prometheus metrics integration from mtcg-common
2. ConsumerMetrics for NATS consumer tracking (service-specific)
3. Simple MetricsRegistry for backward compatibility
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

# Re-export Prometheus metrics from mtcg_common
from mtcg_common.metrics import (
    PrometheusASGIMiddleware,
    metrics_endpoint,
)

__all__ = [
    "PrometheusASGIMiddleware",
    "metrics_endpoint",
    "ConsumerMetrics",
    "get_metrics_registry",
    "MetricsRegistry",
]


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


class _MetricsRegistry:
    """Simple metrics registry for backward compatibility.

    NOTE: HTTP metrics are now tracked via Prometheus (mtcg_common.metrics).
    This registry is kept for NATS consumer metrics tracking only.
    """

    _instance: "_MetricsRegistry | None" = None

    def __init__(self) -> None:
        """Initialize metrics registry."""
        self._consumer_metrics: dict[str, ConsumerMetrics] = {}

    @classmethod
    def get_instance(cls) -> "_MetricsRegistry":
        """Get singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def update_consumer_metrics(
        self,
        consumer_name: str,
        metrics: ConsumerMetrics,
    ) -> None:
        """Update consumer metrics.

        Args:
            consumer_name: Name of the consumer
            metrics: ConsumerMetrics object to store
        """
        self._consumer_metrics[consumer_name] = metrics

    def get_consumer_metrics(self, consumer_name: str) -> ConsumerMetrics | None:
        """Get stored consumer metrics.

        Args:
            consumer_name: Name of the consumer

        Returns:
            ConsumerMetrics object or None if not found
        """
        return self._consumer_metrics.get(consumer_name)

    def reset_metrics(self) -> None:
        """Reset all metrics (primarily for testing)."""
        self._consumer_metrics.clear()

    def get_all_metrics(self) -> dict[str, ConsumerMetrics]:
        """Get all consumer metrics.

        Returns:
            Dictionary mapping consumer name to metrics
        """
        return self._consumer_metrics.copy()


def get_metrics_registry() -> _MetricsRegistry:
    """Get the metrics registry instance.

    Returns:
        MetricsRegistry singleton instance
    """
    return _MetricsRegistry.get_instance()


# Alias for backward compatibility with tests
MetricsRegistry = _MetricsRegistry

