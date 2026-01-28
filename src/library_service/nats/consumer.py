"""NATS JetStream consumer for evt.catalog.resolved.v1."""

import asyncio
import logging

from nats.js import JetStreamContext
from nats.js.api import ConsumerConfig, AckPolicy, DeliverPolicy

from library_service.database import get_session_factory
from library_service.nats.handlers import CatalogResolvedHandler, CONSUMER_NAME

logger = logging.getLogger(__name__)

SUBJECT = "evt.catalog.resolved.v1"
STREAM = "S_EVT"


class CatalogResolvedConsumer:
    """JetStream consumer for catalog resolved events."""

    def __init__(
        self,
        js: JetStreamContext,
        consumer_name: str = CONSUMER_NAME,
    ) -> None:
        """Initialize consumer.

        Args:
            js: JetStream context
            consumer_name: Consumer name for durable subscription
        """
        self._js = js
        self._consumer_name = consumer_name
        self._subscription = None
        self._running = False

    async def start(self) -> None:
        """Start the consumer.

        Creates/updates durable consumer and begins fetching messages.
        """
        # Configure durable consumer
        config = ConsumerConfig(
            durable_name=self._consumer_name,
            filter_subject=SUBJECT,
            ack_policy=AckPolicy.EXPLICIT,
            max_deliver=5,  # Retries before DLQ
            ack_wait=30,  # 30 seconds to process
            deliver_policy=DeliverPolicy.ALL,
        )

        # Subscribe with pull-based consumer
        self._subscription = await self._js.pull_subscribe(
            subject=SUBJECT,
            durable=self._consumer_name,
            stream=STREAM,
            config=config,
        )

        self._running = True
        logger.info(f"Consumer started for {SUBJECT} (stream: {STREAM})")

        # Message processing loop
        while self._running:
            try:
                messages = await self._subscription.fetch(batch=10, timeout=5)
                # Check if we should still be running before processing
                if not self._running:
                    break
                # Process messages - if empty list, loop will continue but check _running
                for msg in messages:
                    if not self._running:
                        break
                    await self._process_message(msg)
                # Small pause to prevent tight CPU loop after processing
                if not messages:
                    await asyncio.sleep(0.1)
                else:
                    # Also pause briefly when we processed messages to avoid tight loop
                    await asyncio.sleep(0.05)
            except asyncio.TimeoutError:
                # No messages - verify we should still be running
                if not self._running:
                    break
                # Small pause to avoid tight CPU loop when idle
                await asyncio.sleep(0.1)
                continue
            except Exception as e:
                logger.exception(f"Error fetching messages: {e}")
                if not self._running:
                    break
                await asyncio.sleep(1)

    async def stop(self) -> None:
        """Stop the consumer."""
        self._running = False
        if self._subscription:
            try:
                await self._subscription.unsubscribe()
            except Exception as e:
                logger.warning(f"Error unsubscribing: {e}")
        logger.info("Consumer stopped")

    async def _process_message(self, msg) -> None:
        """Process a single message.

        Args:
            msg: NATS message
        """
        async with get_session_factory()() as session:
            try:
                handler = CatalogResolvedHandler(session)
                await handler.handle(msg.data)
                await session.commit()
                await msg.ack()
                logger.debug("Message processed and acknowledged")
            except Exception as e:
                logger.exception(f"Error processing message: {e}")
                await session.rollback()
                # Negative acknowledgment with delay for retry
                await msg.nak(delay=5)
