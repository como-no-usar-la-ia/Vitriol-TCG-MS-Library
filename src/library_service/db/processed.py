"""Processed event repository for idempotency."""

import logging
import uuid
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


class ProcessedEventRepository:
    """Repository for library_processed_event table (idempotence)."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize repository.

        Args:
            session: SQLAlchemy async session
        """
        self._session = session

    async def is_processed(
        self,
        event_id: str,
        consumer_name: str,
    ) -> bool:
        """Check if event was already processed.

        Args:
            event_id: Event ID string
            consumer_name: Consumer name

        Returns:
            True if already processed
        """
        result = await self._session.execute(
            text("""
                SELECT 1 FROM library_processed_event
                WHERE event_id = :event_id AND consumer_name = :consumer_name
            """),
            {"event_id": event_id, "consumer_name": consumer_name},
        )
        row = result.first()
        return row is not None

    async def mark_processed(
        self,
        event_id: str,
        consumer_name: str,
    ) -> None:
        """Mark event as processed.

        Args:
            event_id: Event ID string
            consumer_name: Consumer name
        """
        await self._session.execute(
            text("""
                INSERT INTO library_processed_event (id, event_id, consumer_name)
                VALUES (:id, :event_id, :consumer_name)
                ON CONFLICT (event_id, consumer_name) DO NOTHING
            """),
            {"id": str(uuid.uuid4()), "event_id": event_id, "consumer_name": consumer_name},
        )
        logger.debug(f"Marked event {event_id} as processed by {consumer_name}")
