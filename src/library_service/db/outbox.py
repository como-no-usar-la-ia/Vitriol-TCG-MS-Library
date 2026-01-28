"""Outbox repository for reliable event publishing."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from mtcg_events.envelope import EventEnvelope
from sqlalchemy import Row, RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


@dataclass
class OutboxEventRow:
    """Model for outbox_event row."""

    id: uuid.UUID
    event_type: str
    payload: dict
    published_at: datetime | None
    failed_attempts: int
    last_error: str | None
    occurred_at: datetime
    created_at: datetime


class OutboxRepository:
    """Repository for library_outbox_event table."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize repository.

        Args:
            session: SQLAlchemy async session
        """
        self._session = session

    async def insert(self, event: EventEnvelope) -> None:
        """Insert event into outbox.

        Args:
            event: Event envelope to insert
        """
        import json

        outbox_id = uuid.uuid4()

        await self._session.execute(
            text("""
                INSERT INTO library_outbox_event (
                    id, event_id, event_type, schema_version, occurred_at, producer,
                    tenant_id, user_id, correlation_id, idempotency_key, payload,
                    published, failed_attempts
                ) VALUES (
                    :id, :event_id, :event_type, :schema_version, :occurred_at, :producer,
                    :tenant_id, :user_id, :correlation_id, :idempotency_key, :payload,
                    :published, :failed_attempts
                )
            """),
            {
                "id": str(outbox_id),
                "event_id": str(event.event_id),
                "event_type": event.event_type,
                "schema_version": event.schema_version,
                "occurred_at": event.occurred_at,
                "producer": event.producer,
                "tenant_id": event.tenant_id,
                "user_id": event.user_id,
                "correlation_id": event.correlation_id,
                "idempotency_key": event.idempotency_key,
                "payload": json.dumps(event.payload),
                "published": False,
                "failed_attempts": 0,
            },
        )
        logger.debug(f"Inserted outbox event {event.event_id} ({event.event_type})")

    async def get_unpublished(self, limit: int = 100) -> list[OutboxEventRow]:
        """Get unpublished events.

        Args:
            limit: Maximum events to return

        Returns:
            List of unpublished events
        """
        result = await self._session.execute(
            text("""
                SELECT id, event_type, payload, failed_attempts, occurred_at, created_at
                FROM library_outbox_event
                WHERE published = false
                  AND failed_attempts < 5
                ORDER BY occurred_at
                LIMIT :limit
                FOR UPDATE SKIP LOCKED
            """),
            {"limit": limit},
        )

        events: list[OutboxEventRow] = []
        for row in result:
            import json

            payload_str = row[2]
            payload = json.loads(payload_str) if isinstance(payload_str, str) else payload_str

            events.append(
                OutboxEventRow(
                    id=uuid.UUID(str(row[0])),
                    event_type=row[1],
                    payload=payload,
                    published_at=None,
                    failed_attempts=row[3],
                    last_error=None,
                    occurred_at=row[4],
                    created_at=row[5],
                )
            )
        return events

    async def mark_published(self, outbox_id: uuid.UUID) -> None:
        """Mark event as published.

        Args:
            outbox_id: Outbox event UUID
        """
        await self._session.execute(
            text("""
                UPDATE library_outbox_event
                SET published = true,
                    published_at = NOW()
                WHERE id = :id
            """),
            {"id": str(outbox_id)},
        )
        logger.debug(f"Marked outbox event {outbox_id} as published")

    async def increment_retry(
        self,
        outbox_id: uuid.UUID,
        error: str,
    ) -> None:
        """Increment retry counter for failed event.

        Args:
            outbox_id: Outbox event UUID
            error: Error message
        """
        await self._session.execute(
            text("""
                UPDATE library_outbox_event
                SET failed_attempts = failed_attempts + 1,
                    error_message = :error,
                    last_attempt_at = NOW()
                WHERE id = :id
            """),
            {"id": str(outbox_id), "error": error},
        )
        logger.warning(f"Incremented retry for outbox event {outbox_id}: {error}")

    async def move_to_poison(self, limit: int = 100) -> int:
        """Move events with failed_attempts >= 5 to poison table.

        Args:
            limit: Maximum events to move

        Returns:
            Number of events moved
        """
        result = await self._session.execute(
            text("""
                WITH moved AS (
                    DELETE FROM library_outbox_event
                    WHERE id IN (
                        SELECT id FROM library_outbox_event
                        WHERE published = false
                          AND failed_attempts >= 5
                        ORDER BY created_at
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                    )
                    RETURNING id, event_id, event_type, payload,
                              failed_attempts, error_message
                )
                INSERT INTO library_outbox_poison (
                    original_id, event_id, event_type, payload,
                    failed_attempts, error_message
                )
                SELECT id, event_id, event_type, payload,
                       failed_attempts, error_message
                FROM moved
                RETURNING original_id
            """),
            {"limit": limit},
        )
        moved_ids = [row[0] for row in result]
        count = len(moved_ids)
        if count > 0:
            logger.warning(f"Moved {count} events to library_outbox_poison table")
        return count
