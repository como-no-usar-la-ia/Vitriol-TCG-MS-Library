"""Outbox repository for reliable event publishing (uses mtcg-nats-common)."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from mtcg_events.envelope import EventEnvelope
from mtcg_nats_common import (
    BaseOutboxRepository,
    ProcessedEventRepository as BaseProcessedEventRepository,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.config import get_settings

logger = logging.getLogger(__name__)

SERVICE_NAME = "library"
DEFAULT_MAX_RETRY_COUNT = 5


@dataclass
class OutboxEventRow:
    """Model for outbox_event_unified row (Library-specific, simplified).

    This is a simplified version that only includes fields used by Library Service.
    """

    id: uuid.UUID
    service_name: str
    event_id: str
    event_type: str
    payload: dict
    published_at: datetime | None
    retry_count: int
    last_error: str | None
    occurred_at: datetime
    created_at: datetime


class OutboxRepository(BaseOutboxRepository):
    """Repository for outbox_event_unified table (Library Service)."""

    @property
    def service_name(self) -> str:
        """Get service name for filtering."""
        return SERVICE_NAME

    async def get_unpublished(self, limit: int = 100, max_retry_count: int | None = None) -> list[OutboxEventRow]:
        """Get unpublished events.

        Args:
            limit: Maximum events to return
            max_retry_count: Maximum retry count (defaults to LIBRARY_OUTBOX_MAX_RETRY_COUNT env var, default: 5)

        Returns:
            List of unpublished events
        """
        if max_retry_count is None:
            try:
                settings = get_settings()
                max_retry_count = settings.outbox_max_retry_count
            except Exception:
                max_retry_count = DEFAULT_MAX_RETRY_COUNT

        result = await self._session.execute(
            text("""
                SELECT id, service_name, event_id, event_type, payload, retry_count,
                       last_error, occurred_at, created_at
                FROM outbox_event_unified
                WHERE service_name = :service_name
                  AND published = FALSE
                  AND retry_count < :max_retry_count
                ORDER BY occurred_at
                LIMIT :limit
                FOR UPDATE SKIP LOCKED
            """),
            {"service_name": SERVICE_NAME, "limit": limit, "max_retry_count": max_retry_count},
        )

        events: list[OutboxEventRow] = []
        for row in result:
            import json

            payload_str = row[4]
            payload = json.loads(payload_str) if isinstance(payload_str, str) else payload_str

            events.append(
                OutboxEventRow(
                    id=uuid.UUID(str(row[0])),
                    service_name=row[1],
                    event_id=row[2],
                    event_type=row[3],
                    payload=payload,
                    published_at=None,
                    retry_count=row[5],
                    last_error=row[6] if len(row) > 6 else None,
                    occurred_at=row[7],
                    created_at=row[8],
                )
            )
        return events


class ProcessedEventRepository(BaseProcessedEventRepository):
    """Repository for processed_event_unified table (Library Service).

    This wrapper pre-configures the service name for backward compatibility.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize repository with Library service name.

        Args:
            session: SQLAlchemy async session
        """
        super().__init__(session, SERVICE_NAME)
