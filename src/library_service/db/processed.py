"""Processed event repository for idempotency (UNIFIED)."""

import logging
import uuid
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

SERVICE_NAME = "library"


class ProcessedEventRepository:
    """Repository for processed_event_unified table (idempotence)."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize repository.

        Args:
            session: SQLAlchemy async session
        """
        self._session = session

    async def is_processed(
        self,
        event_id: UUID,
        consumer_name: str,
    ) -> bool:
        """Check if event was already processed.

        Args:
            event_id: Event UUID
            consumer_name: Consumer name

        Returns:
            True if already processed
        """
        result = await self._session.execute(
            text("""
                SELECT 1 FROM processed_event_unified
                WHERE service_name = :service_name
                  AND event_id = :event_id
                  AND consumer_name = :consumer_name
            """),
            {
                "service_name": SERVICE_NAME,
                "event_id": str(event_id),
                "consumer_name": consumer_name
            }
        )
        row = result.first()
        return row is not None

    async def mark_processed(
        self,
        event_id: UUID,
        consumer_name: str,
    ) -> None:
        """Mark event as processed.

        Args:
            event_id: Event UUID
            consumer_name: Consumer name
        """
        await self._session.execute(
            text("""
                INSERT INTO processed_event_unified (service_name, event_id, consumer_name)
                VALUES (:service_name, :event_id, :consumer_name)
                ON CONFLICT (service_name, event_id, consumer_name) DO NOTHING
            """),
            {
                "service_name": SERVICE_NAME,
                "event_id": str(event_id),
                "consumer_name": consumer_name
            }
        )
        logger.debug(f"[{SERVICE_NAME}] Marked event {event_id} as processed by {consumer_name}")
