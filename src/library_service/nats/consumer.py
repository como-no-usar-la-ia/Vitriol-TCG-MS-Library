"""NATS JetStream consumer for evt.catalog.resolved.v1."""

import asyncio
import logging
from datetime import datetime, timezone, timedelta

from nats.js import JetStreamContext
from nats.js.api import ConsumerConfig, AckPolicy, DeliverPolicy

from library_service.api.metrics import ConsumerMetrics, get_metrics_registry
from library_service.config import get_settings
from library_service.database import get_session_factory
from library_service.nats.handlers import CatalogResolvedHandler, CONSUMER_NAME
from mtcg_common.metrics import NATSMessageTracker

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

        # Metrics tracking
        self._messages_processed = 0
        self._messages_failed = 0
        self._last_processed_at = None
        self._oldest_message_timestamp = None
        self._metrics_task = None

    async def start(self) -> None:
        """Start the consumer.

        Creates/updates durable consumer and begins fetching messages.
        """
        settings = get_settings()
        # Configure durable consumer
        config = ConsumerConfig(
            durable_name=self._consumer_name,
            filter_subject=SUBJECT,
            ack_policy=AckPolicy.EXPLICIT,
            max_deliver=settings.nats_max_deliver,
            ack_wait=settings.nats_ack_wait_seconds,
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

        # Start metrics update task and store reference
        self._metrics_task = asyncio.create_task(self._update_metrics_periodically())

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
                    # Track oldest message timestamp
                    timestamp = self._get_message_timestamp(msg)
                    if self._oldest_message_timestamp is None or timestamp < self._oldest_message_timestamp:
                        self._oldest_message_timestamp = timestamp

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

        # Cancel metrics task if running
        if self._metrics_task and not self._metrics_task.done():
            self._metrics_task.cancel()
            try:
                await self._metrics_task
            except asyncio.CancelledError:
                pass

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
        subject = msg.subject or SUBJECT
        with NATSMessageTracker("library", self._consumer_name, subject) as tracker:
            async with get_session_factory()() as session:
                try:
                    handler = CatalogResolvedHandler(session)
                    await handler.handle(msg.data)
                    await session.commit()
                    await msg.ack()
                    tracker.success()
                    self._messages_processed += 1
                    self._last_processed_at = datetime.now(timezone.utc)
                    logger.debug("Message processed and acknowledged")
                except Exception as e:
                    self._messages_failed += 1
                    tracker.error()
                    logger.exception(f"Error processing message: {e}")
                    await session.rollback()
                    # Negative acknowledgment with delay for retry
                    await msg.nak(delay=5)

    def _get_message_timestamp(self, msg) -> datetime:
        """Extract timestamp from message metadata.

        Args:
            msg: NATS message

        Returns:
            Message timestamp or current time if not found
        """
        try:
            metadata = msg.metadata
            if metadata and "timestamp" in metadata:
                # NATS timestamp is in nanoseconds since Unix epoch
                return datetime.fromtimestamp(float(metadata["timestamp"]) / 1e9, tz=timezone.utc)
            elif metadata and "published" in metadata:
                return datetime.fromisoformat(metadata["published"].replace("Z", "+00:00"))
        except Exception:
            pass
        return datetime.now(timezone.utc)

    async def _update_metrics_periodically(self) -> None:
        """Periodically update metrics registry with consumer stats."""
        while self._running:
            try:
                await asyncio.sleep(5)  # Update every 5 seconds

                if not self._running:
                    break

                # Calculate lag
                lag_seconds = 0.0
                if self._oldest_message_timestamp:
                    lag_seconds = (datetime.now(timezone.utc) - self._oldest_message_timestamp).total_seconds()

                # Create metrics object
                metrics = ConsumerMetrics(
                    stream_name=STREAM,
                    consumer_name=self._consumer_name,
                    subject=SUBJECT,
                    messages_processed=self._messages_processed,
                    messages_failed=self._messages_failed,
                    last_processed_at=self._last_processed_at,
                    oldest_message_age_seconds=lag_seconds,
                    is_running=self._running,
                )

                # Update registry
                registry = get_metrics_registry()
                registry.update_consumer_metrics(self._consumer_name, metrics)

            except Exception as e:
                logger.exception(f"Error updating metrics: {e}")

    def get_metrics(self) -> ConsumerMetrics:
        """Get current consumer metrics.

        Returns:
            ConsumerMetrics object
        """
        lag_seconds = 0.0
        if self._oldest_message_timestamp:
            lag_seconds = (datetime.now(timezone.utc) - self._oldest_message_timestamp).total_seconds()

        return ConsumerMetrics(
            stream_name=STREAM,
            consumer_name=self._consumer_name,
            subject=SUBJECT,
            messages_processed=self._messages_processed,
            messages_failed=self._messages_failed,
            last_processed_at=self._last_processed_at,
            oldest_message_age_seconds=lag_seconds,
            is_running=self._running,
        )
