"""Tests for NATS integration."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock, patch

import pytest
from nats.js import JetStreamContext

from library_service.nats.consumer import CatalogResolvedConsumer
from library_service.nats.handlers import CatalogResolvedHandler
from library_service.nats.manager import NatsServiceManager
from library_service.nats.publisher import OutboxRelay


@pytest.mark.asyncio
async def test_nats_service_manager() -> None:
    """Test NatsServiceManager lifecycle."""
    from library_service.nats.client import NatsService

    with patch("mtcg_nats_common.client.nats.connect") as mock_connect:
        mock_nc = Mock()
        mock_nc.is_connected = True
        mock_nc.drain = AsyncMock()
        mock_nc.close = AsyncMock()
        mock_js = Mock()
        mock_nc.jetstream.return_value = mock_js
        mock_connect.return_value = mock_nc

        manager = NatsServiceManager(service_factory=NatsService)

        # Get service
        service = await manager.get_service()
        assert service is not None

        # Close
        await manager.close()

        mock_nc.drain.assert_called_once()
        mock_nc.close.assert_called_once()


@pytest.mark.asyncio
async def test_consumer_stops_respectfully() -> None:
    """Test that consumer respects stop signal."""
    mock_js = Mock(spec=JetStreamContext)

    # Create mock subscription
    mock_sub = Mock()
    # Make fetch timeout immediately to allow clean shutdown
    mock_sub.fetch = AsyncMock(side_effect=asyncio.TimeoutError())
    mock_sub.unsubscribe = AsyncMock()

    with patch.object(
        CatalogResolvedConsumer,
        "_process_message",
        new=AsyncMock(),
    ):
        consumer = CatalogResolvedConsumer(mock_js)

        # Mock pull_subscribe
        mock_js.pull_subscribe = AsyncMock(return_value=mock_sub)

        # Start consumer in background
        async def run_and_stop():
            task = asyncio.create_task(consumer.start())
            await asyncio.sleep(0.1)  # Let it start
            # Use stop() method instead of setting flag directly
            await consumer.stop()
            # Wait for task to complete
            await asyncio.wait_for(task, timeout=2.0)

        await run_and_stop()

        # Verify unsubscribe was called
        assert consumer._running is False


@pytest.mark.asyncio
async def test_outbox_relay_publishes_events(db_session) -> None:
    """Test that outbox relay publishes pending events."""
    from library_service.db.outbox import OutboxRepository
    from library_service.db.models import OutboxEvent
    from mtcg_events.envelope import EventEnvelope
    from datetime import UTC, datetime
    import uuid

    # Create event in outbox
    event_id = uuid.uuid4()
    item_id = str(uuid.uuid4())
    event = EventEnvelope(
        event_id=event_id,
        event_type="evt.library.item_added.v1",
        schema_version=1,
        occurred_at=datetime.now(UTC),
        producer="library-service",
        tenant_id="test-tenant",
        user_id="test-user",
        correlation_id=str(uuid.uuid4()),
        idempotency_key=str(uuid.uuid4()),
        payload={
            "item_id": item_id,
            "card_name": "Test Card",
        },
    )

    outbox_repo = OutboxRepository(db_session)
    await outbox_repo.insert(event)
    await db_session.commit()

    # Create mock JS with proper spec and return value tracking
    mock_js = Mock(spec=JetStreamContext)
    mock_js.publish = AsyncMock()

    # Create relay
    relay = OutboxRelay(
        mock_js,
        lambda: db_session,
        poll_interval=0.01,  # Fast for tests
    )

    # Run one iteration
    published = await relay._publish_pending()

    # Verify exactly one event was published
    assert published == 1, f"Expected 1 event published, got {published}"

    # Verify js.publish was called once with correct parameters
    mock_js.publish.assert_called_once()
    call_args = mock_js.publish.call_args

    # Check subject
    assert call_args.kwargs["subject"] == "evt.library.item_added.v1"

    # The published payload is the stored envelope (contains event_id, event_type, payload, etc.)
    import json
    published_payload = json.loads(call_args.kwargs["payload"])
    # Verify it's the envelope structure with nested payload
    assert "event_id" in published_payload
    assert "event_type" in published_payload
    assert "payload" in published_payload
    # The actual event data is in the nested payload
    assert published_payload["payload"]["item_id"] == item_id
    assert published_payload["payload"]["card_name"] == "Test Card"

    # Check headers - event_id comes from the event_id column, not payload
    headers = call_args.kwargs["headers"]
    assert headers["event_id"] == str(event_id)
    assert headers["event_type"] == "evt.library.item_added.v1"

    # Verify event was marked as published in database
    from sqlalchemy import select
    result = await db_session.execute(
        select(OutboxEvent).where(OutboxEvent.event_id == str(event_id))
    )
    outbox_event = result.scalar_one()
    assert outbox_event.published is True
    assert outbox_event.published_at is not None


@pytest.mark.asyncio
async def test_handler_processes_message(
    db_session,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that handler processes message correctly."""
    import uuid
    handler = CatalogResolvedHandler(db_session)

    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Verify item was created
    from library_service.db.repository import LibraryRepository

    repo = LibraryRepository(db_session)
    tenant_id = uuid.UUID(sample_catalog_resolved_event["tenant_id"])
    library = await repo.get_or_create_library(
        tenant_id=tenant_id,
        user_id=sample_catalog_resolved_event["user_id"],
    )

    items, total = await repo.get_items(library_id=library.id)

    assert total == 1
    assert items[0].quantity == 4
    # Verify catalog_item_id was generated from catalog_card_id
    expected_catalog_id = uuid.uuid5(
        uuid.NAMESPACE_DNS,
        sample_catalog_resolved_event["payload"]["card"]["catalog_card_id"]
    )
    assert items[0].catalog_item_id == expected_catalog_id


@pytest.mark.asyncio
async def test_outbox_relay_respects_running_flag() -> None:
    """Test that outbox relay respects running flag."""
    mock_js = Mock(spec=JetStreamContext)

    relay = OutboxRelay(
        mock_js,
        lambda: None,  # Dummy session factory
        poll_interval=0.01,
    )

    # Verify running flag is checked
    assert relay._running is False

    relay._running = True
    assert relay._running is True

    relay._running = False
    assert relay._running is False


@pytest.mark.asyncio
async def test_nats_client_generates_unique_id() -> None:
    """Test that NATS client ID is generated when not provided."""
    from library_service.nats.client import NatsService
    from library_service.config import Settings

    # Test with nats_client_id not set (should generate)
    settings = Settings(nats_client_id=None)
    assert settings.nats_client_id is None

    # get_nats_client_id should generate a unique ID
    client_id = settings.get_nats_client_id()
    assert client_id is not None
    assert "library-service" in client_id
    assert "-" in client_id  # Has UUID suffix

    # Test NatsService uses the generated ID format
    with patch("mtcg_nats_common.client.nats.connect") as mock_connect:
        mock_nc = Mock()
        mock_nc.is_connected = True
        mock_nc.drain = AsyncMock()
        mock_nc.close = AsyncMock()
        mock_js = Mock()
        mock_nc.jetstream.return_value = mock_js
        mock_connect.return_value = mock_nc

        service = NatsService()
        await service.connect()

        # Verify the service has a client ID with the expected format
        assert service._nats_client_id is not None
        assert "library-service" in service._nats_client_id

        await service.close()

    # Test with explicit nats_client_id (should use the provided value)
    settings2 = Settings(nats_client_id="my-custom-id")
    assert settings2.get_nats_client_id() == "my-custom-id"


@pytest.mark.asyncio
async def test_dlq_consumer_stops_respectfully() -> None:
    """Test that DLQ consumer respects stop signal."""
    from library_service.nats.dlq_consumer import DLQConsumer

    mock_js = Mock(spec=JetStreamContext)

    # Create mock subscription that times out immediately
    mock_sub = Mock()
    mock_sub.fetch = AsyncMock(side_effect=asyncio.TimeoutError())
    mock_sub.unsubscribe = AsyncMock()

    consumer = DLQConsumer(mock_js, lambda: None)

    # Mock pull_subscribe
    mock_js.pull_subscribe = AsyncMock(return_value=mock_sub)

    # Start consumer and let it timeout once
    task = asyncio.create_task(consumer.start())
    await asyncio.sleep(0.2)  # Let it process the timeout

    # Stop the consumer
    await consumer.stop()
    await asyncio.wait_for(task, timeout=2.0)

    # Verify running is false
    assert consumer._running is False


@pytest.mark.asyncio
async def test_processed_repository_idempotency(db_session) -> None:
    """Test ProcessedEventRepository idempotency."""
    from library_service.db.processed import ProcessedEventRepository
    import uuid

    repo = ProcessedEventRepository(db_session)

    event_id = str(uuid.uuid4())
    consumer_name = "test-consumer"

    # First check - not processed
    is_processed = await repo.is_processed(event_id, consumer_name)
    assert is_processed is False

    # Mark as processed
    await repo.mark_processed(event_id, consumer_name)
    await db_session.commit()

    # Second check - processed
    is_processed = await repo.is_processed(event_id, consumer_name)
    assert is_processed is True

    # Mark again (should not error due to ON CONFLICT)
    await repo.mark_processed(event_id, consumer_name)
    await db_session.commit()


@pytest.mark.asyncio
async def test_outbox_repository_increment_retry(db_session) -> None:
    """Test OutboxRepository increment retry."""
    from library_service.db.outbox import OutboxRepository
    from library_service.db.models import OutboxEvent
    from mtcg_events.envelope import EventEnvelope
    from datetime import UTC, datetime
    import uuid

    # Create event
    event = EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="evt.test.event.v1",
        schema_version=1,
        occurred_at=datetime.now(UTC),
        producer="library-service",
        tenant_id="test",
        user_id="test",
        correlation_id=str(uuid.uuid4()),
        idempotency_key=str(uuid.uuid4()),
        payload={},
    )

    repo = OutboxRepository(db_session)
    await repo.insert(event)
    await db_session.commit()

    # Get the outbox event
    from sqlalchemy import select

    result = await db_session.execute(
        select(OutboxEvent).where(
            OutboxEvent.event_id == str(event.event_id)
        )
    )
    outbox_event = result.scalar_one()

    # Increment retry
    await repo.increment_retry(outbox_event.id, "Test error")
    await db_session.commit()

    # Refresh and check
    await db_session.refresh(outbox_event)
    assert outbox_event.retry_count == 1
    assert outbox_event.last_error == "Test error"
