"""Outbox relay for publishing events to NATS."""

import asyncio
import json
import logging

from nats.js import JetStreamContext

from library_service.config import get_settings
from library_service.db.outbox import OutboxRepository

logger = logging.getLogger(__name__)


class OutboxRelay:
    """Relay that reads outbox and publishes to NATS.

    This implements the outbox pattern to reliably publish events.
    It runs in a background loop, polling for unpublished events.
    """

    def __init__(
        self,
        js: JetStreamContext,
        session_factory,
        batch_size: int | None = None,
        poll_interval: float | None = None,
        poison_interval: int = 60,
        max_retry_count: int | None = None,
    ) -> None:
        """Initialize outbox relay.

        Args:
            js: JetStream context
            session_factory: Factory for creating DB sessions
            batch_size: Max events to fetch per poll (from settings)
            poll_interval: Seconds to wait between polls when no events (from settings)
            poison_interval: Number of poll cycles between moving poison messages (0 = disabled)
            max_retry_count: Maximum retry count before poison (from settings, default: 5)
        """
        self._js = js
        self._session_factory = session_factory
        settings = get_settings()
        self._batch_size = batch_size or settings.outbox_relay_batch_size
        self._poll_interval = poll_interval or settings.outbox_relay_interval_seconds
        self._max_retry_count = max_retry_count or settings.outbox_max_retry_count
        self._poison_interval = poison_interval
        self._running = False
        self._poll_count = 0

    async def start(self) -> None:
        """Start the relay loop."""
        self._running = True
        logger.info("Outbox relay started")

        while self._running:
            try:
                # Check _running before expensive operation
                if not self._running:
                    break

                # Periodically move poison messages to outbox_poison table
                self._poll_count += 1
                if self._poison_interval > 0 and self._poll_count >= self._poison_interval:
                    await self._move_poison_messages()
                    self._poll_count = 0

                published = await self._publish_pending()
                # Check _running again after processing
                if not self._running:
                    break
                # Always yield the event loop with a small pause
                if published == 0:
                    await asyncio.sleep(self._poll_interval)
                else:
                    # Small pause between batches even when there's work
                    await asyncio.sleep(0.01)
            except Exception as e:
                logger.exception(f"Error in outbox relay: {e}")
                if not self._running:
                    break
                await asyncio.sleep(self._poll_interval)

    async def stop(self) -> None:
        """Stop the relay loop."""
        self._running = False
        logger.info("Outbox relay stopped")

    async def _publish_pending(self) -> int:
        """Publish pending events from outbox.

        Returns:
            Number of events published
        """
        # Handle both session_factory()() pattern and direct session pattern
        factory_result = self._session_factory()
        if callable(factory_result):
            async with factory_result() as session:
                return await self._process_batch(session)
        else:
            async with factory_result as session:
                return await self._process_batch(session)

    async def _process_batch(self, session) -> int:
        """Process a batch of events.

        Args:
            session: Database session

        Returns:
            Number of events published
        """
        repo = OutboxRepository(session)
        events = await repo.get_unpublished(limit=self._batch_size, max_retry_count=self._max_retry_count)

        if not events:
            return 0

        published = 0
        for event in events:
            try:
                # Publish to NATS
                # Subject is derived from event_type (e.g., evt.library.item_added.v1)
                subject = event.event_type
                await self._js.publish(
                    subject=subject,
                    payload=json.dumps(event.payload).encode(),
                    headers={
                        "event_id": str(event.event_id),
                        "event_type": event.event_type,
                    },
                )

                # Mark as published
                await repo.mark_published(event.id)
                published += 1
                logger.debug(f"Published event {event.event_id} to {subject}")

                # Commit per event to avoid losing marks on crash
                await session.commit()

            except Exception as e:
                logger.error(f"Failed to publish event {event.id}: {e}")
                await session.rollback()
                await repo.increment_retry(event.id, str(e))
                await session.commit()

        if published > 0:
            logger.info(f"Published {published} events")

        return published

    async def _move_poison_messages(self) -> None:
        """Move poison messages to outbox_poison table.

        Messages with retry_count >= max_retry_count are considered poison.

        This should be called periodically to clean up failed events.
        """
        settings = get_settings()
        try:
            async with self._session_factory()() as session:
                repo = OutboxRepository(session)
                moved = await repo.move_to_poison(limit=settings.dlq_poison_message_limit)
                if moved > 0:
                    logger.warning(f"Moved {moved} poison messages to outbox_poison_unified table")
        except Exception as e:
            logger.error(f"Failed to move poison messages: {e}")
