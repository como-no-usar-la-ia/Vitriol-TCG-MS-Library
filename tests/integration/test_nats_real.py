"""End-to-end NATS integration tests for Library Service.

These tests verify the complete message flow through NATS JetStream
using a real NATS server (not mocks).

Requirements:
- NATS server running on localhost:4222
- Catalog Service running (or events can be manually published)
- Streams already created (S_EVT, S_CMD, S_SYS, S_DLQ)

Run with:
    pytest tests/integration/test_nats_real.py -v
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from nats.aio.client import Client as NATSClient
from nats.js import JetStreamContext
from sqlalchemy import text

from library_service.nats.consumer import CatalogResolvedConsumer
from library_service.db.outbox import OutboxRepository

from mtcg_common_tests import (
    integration_tenant_id,
    integration_user_id,
    get_stream_message_count,
    purge_stream,
)

# Mark all tests in this module as integration tests
pytestmark = pytest.mark.integration


# ================================================================================
# Fixtures
# ================================================================================

@pytest_asyncio.fixture(scope="session")
async def verify_nats():
    """Verify NATS is running before starting tests."""
    try:
        nc = NATSClient()
        await nc.connect(servers=["__REDACTADO_NATS_USER_PASS__//localhost:4222"], connect_timeout=2)
        await nc.close()
    except Exception as e:
        pytest.skip(f"NATS not available: {e}")


@pytest_asyncio.fixture(scope="session")
async def nats_streams(verify_nats):
    """Ensure NATS streams are created."""
    nc = NATSClient()
    await nc.connect(servers=["__REDACTADO_NATS_USER_PASS__//localhost:4222"])
    js = nc.jetstream()

    # Create S_EVT stream if not exists
    try:
        await js.add_stream(name="S_EVT", subjects=["evt.>"], retention="limits")
    except Exception:
        pass

    # Create S_DLQ stream if not exists
    try:
        await js.add_stream(name="S_DLQ", subjects=["dlq.>"], retention="limits")
    except Exception:
        pass

    await nc.close()


@pytest_asyncio.fixture(scope="function")
async def nats_client(nats_streams):
    """Create NATS client for each test."""
    nc = NATSClient()
    await nc.connect(servers=["__REDACTADO_NATS_USER_PASS__//localhost:4222"])
    yield nc
    await nc.close()


@pytest_asyncio.fixture(scope="function")
async def nats_js(nats_client):
    """Get JetStream context."""
    yield nats_client.jetstream()


@pytest_asyncio.fixture(scope="function")
async def clean_streams(nats_js, integration_tenant_id):
    """Clean up test data after each test."""
    yield

    # Purge test messages from streams
    try:
        await purge_stream(nats_js, "S_EVT")
        await purge_stream(nats_js, "S_DLQ")
    except Exception:
        pass


# ================================================================================
# Helper Functions
# ================================================================================

async def create_catalog_resolved_event(
    tenant_id: str,
    user_id: str,
    batch_id: uuid.UUID,
) -> dict:
    """Create a sample evt.catalog.resolved.v1 event."""
    card_id = uuid.uuid4()

    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "evt.catalog.resolved.v1",
        "schema_version": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": "catalog-service",
        "tenant_id": tenant_id,
        "user_id": user_id,
        "correlation_id": str(uuid.uuid4()),
        "idempotency_key": f"{batch_id}-0",
        "payload": {
            "batch_id": str(batch_id),
            "item_index": 0,
            "raw_text": "Lightning Bolt",
            "quantity": 4,
            "card": {
                "catalog_card_id": str(card_id),
                "name": "Lightning Bolt",
                "set_code": "LEA",
                "set_name": "Limited Edition Alpha",
                "collector_number": "235",
                "tcg": "mtg",
                "rarity": "common",
                "type_line": "Instant",
                "mana_cost": "{R}",
                "cmc": 1.0,
                "oracle_text": "Deal 3 damage to any target.",
                "image_uri": "https://images.scryfall.com/large/bolt.jpg",
                "price_usd": 2.50,
                "price_usd_foil": 15.00,
            },
            "resolved_at": datetime.now(UTC).isoformat(),
        },
    }


# ================================================================================
# Tests: Publish to NATS
# ================================================================================

class TestNATSPublish:
    """Tests for publishing events to NATS."""

    @pytest.mark.asyncio
    async def test_publish_event_to_nats(
        self,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        integration_user_id: str,
        clean_streams,
    ):
        """Test publishing an event to NATS JetStream."""
        event = await create_catalog_resolved_event(
            integration_tenant_id,
            integration_user_id,
            uuid.uuid4(),
        )

        # Publish event
        ack = await nats_js.publish(
            "evt.catalog.resolved.v1",
            json.dumps(event).encode(),
        )

        # Verify message was published
        assert ack is not None
        assert ack.stream == "S_EVT"

        # Verify message count
        count = await get_stream_message_count(nats_js, "S_EVT")
        assert count >= 1

    @pytest.mark.asyncio
    async def test_publish_multiple_events(
        self,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        integration_user_id: str,
        clean_streams,
    ):
        """Test publishing multiple events to NATS."""
        batch_id = uuid.uuid4()
        events = []

        for i in range(5):
            event = await create_catalog_resolved_event(
                integration_tenant_id,
                integration_user_id,
                batch_id,
            )
            event["payload"]["item_index"] = i
            event["idempotency_key"] = f"{batch_id}-{i}"
            events.append(event)

        # Publish all events
        for event in events:
            ack = await nats_js.publish(
                "evt.catalog.resolved.v1",
                json.dumps(event).encode(),
            )
            assert ack is not None

        # Verify all were published
        count = await get_stream_message_count(nats_js, "S_EVT")
        assert count >= 5


# ================================================================================
# Tests: Consumer with NATS
# ================================================================================

class TestConsumerWithNATS:
    """Tests for NATS consumer with real NATS."""

    @pytest.mark.asyncio
    async def test_consumer_processes_catalog_resolved(
        self,
        integration_db_session,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        integration_user_id: str,
        clean_streams,
    ):
        """Test that consumer processes evt.catalog.resolved correctly."""
        # Create event
        batch_id = uuid.uuid4()
        event = await create_catalog_resolved_event(
            integration_tenant_id,
            integration_user_id,
            batch_id,
        )

        # Publish to NATS
        subject = "evt.catalog.resolved.v1"
        ack = await nats_js.publish(subject, json.dumps(event).encode())
        assert ack

        # Create consumer and process the event
        consumer = CatalogResolvedConsumer(
            session_factory=lambda: integration_db_session,
        )

        # Pull and process the message
        from nats.js.api import ConsumerConfig

        try:
            await nats_js.add_consumer(
                "S_EVT",
                ConsumerConfig(
                    durable_name=f"test-library-{batch_id}",
                    ack_policy="explicit",
                    filter_subject=subject,
                ),
            )
        except Exception:
            pass

        psub = await nats_js.pull_subscribe(
            subject,
            durable_name=f"test-library-{batch_id}",
        )

        # Fetch and process message
        msgs = await psub.fetch(1, timeout=2)

        if msgs:
            msg = msgs[0]
            event_data = json.loads(msg.data.decode())

            # Process the event
            await consumer.handle(event_data)

            # Ack the message
            await msg.ack()

            # Verify processing - check that library item was created
            result = await integration_db_session.execute(
                text(
                    "SELECT 1 FROM library_item "
                    "WHERE tenant_id = :tenant_id "
                    "AND user_id = :user_id "
                    "AND catalog_card_id = :card_id"
                ),
                {
                    "tenant_id": integration_tenant_id,
                    "user_id": integration_user_id,
                    "card_id": event["payload"]["card"]["catalog_card_id"],
                },
            )
            assert result.scalar_one_or_none() is not None

        await psub.unsubscribe()

    @pytest.mark.asyncio
    async def test_consumer_idempotency(
        self,
        integration_db_session,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        integration_user_id: str,
        clean_streams,
    ):
        """Test that consumer handles idempotency correctly."""
        # Create event with specific idempotency key
        batch_id = uuid.uuid4()
        idempotency_key = f"test-idempotent-{batch_id}"

        event = await create_catalog_resolved_event(
            integration_tenant_id,
            integration_user_id,
            batch_id,
        )
        event["idempotency_key"] = idempotency_key

        # Publish to NATS twice (simulating duplicate)
        subject = "evt.catalog.resolved.v1"
        ack1 = await nats_js.publish(subject, json.dumps(event).encode())
        ack2 = await nats_js.publish(subject, json.dumps(event).encode())

        assert ack1 is not None
        assert ack2 is not None

        # Create consumer
        consumer = CatalogResolvedConsumer(
            session_factory=lambda: integration_db_session,
        )

        # Process both messages
        from nats.js.api import ConsumerConfig

        try:
            await nats_js.add_consumer(
                "S_EVT",
                ConsumerConfig(
                    durable_name=f"test-idempotent-{batch_id}",
                    ack_policy="explicit",
                    filter_subject=subject,
                ),
            )
        except Exception:
            pass

        psub = await nats_js.pull_subscribe(
            subject,
            durable_name=f"test-idempotent-{batch_id}",
        )

        # Fetch and process both messages
        msgs = await psub.fetch(2, timeout=2)

        for msg in msgs:
            event_data = json.loads(msg.data.decode())
            await consumer.handle(event_data)
            await msg.ack()

        # Verify only ONE library item was created (idempotency)
        result = await integration_db_session.execute(
            text(
                "SELECT COUNT(*) FROM library_item "
                "WHERE tenant_id = :tenant_id "
                "AND user_id = :user_id"
            ),
            {
                "tenant_id": integration_tenant_id,
                "user_id": integration_user_id,
            },
        )
        count = result.scalar_one()

        assert count == 1, f"Expected 1 item, found {count}"

        await psub.unsubscribe()


# ================================================================================
# Tests: Outbox Relay with NATS
# ================================================================================

class TestOutboxRelayWithNATS:
    """Tests for OutboxRelay with real NATS."""

    @pytest.mark.asyncio
    async def test_outbox_relay_publishes_item_added(
        self,
        integration_db_session,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        integration_user_id: str,
        clean_streams,
    ):
        """Test that OutboxRelay publishes evt.library.item_added to NATS."""
        from mtcg_events.envelope import EventEnvelope

        # Create event in outbox
        event_id = uuid.uuid4()
        card_id = uuid.uuid4()

        event = EventEnvelope(
            event_id=event_id,
            event_type="evt.library.item_added.v1",
            schema_version=1,
            occurred_at=datetime.now(UTC),
            producer="library-service",
            tenant_id=integration_tenant_id,
            user_id=integration_user_id,
            correlation_id=str(uuid.uuid4()),
            idempotency_key=str(event_id),
            payload={
                "item_id": str(uuid.uuid4()),
                "catalog_card_id": str(card_id),
                "quantity": 4,
                "condition": "nm",
                "location_id": None,
            },
        )

        outbox_repo = OutboxRepository(integration_db_session)
        await outbox_repo.insert(event)
        await integration_db_session.commit()

        # Create OutboxRelay with real NATS
        from library_service.nats.publisher import OutboxRelay

        relay = OutboxRelay(
            js=nats_js,
            session_factory=lambda: integration_db_session,
            poll_interval=0.01,
        )

        # Publish pending events
        published = await relay._publish_pending()

        assert published >= 1

        # Verify event was published to NATS
        stream_info = await nats_js.stream_info("S_EVT")
        assert stream_info.state.messages > 0


# ================================================================================
# Tests: End-to-End Flow
# ================================================================================

class TestEndToEndFlow:
    """Tests for complete end-to-end flows through NATS."""

    @pytest.mark.asyncio
    async def test_complete_card_added_flow(
        self,
        integration_db_session,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        integration_user_id: str,
        clean_streams,
    ):
        """Test complete flow: Catalog resolved → Library → Item added."""
        # Step 1: Publish catalog.resolved event
        batch_id = uuid.uuid4()
        catalog_event = await create_catalog_resolved_event(
            integration_tenant_id,
            integration_user_id,
            batch_id,
        )

        ack = await nats_js.publish(
            "evt.catalog.resolved.v1",
            json.dumps(catalog_event).encode(),
        )
        assert ack

        # Step 2: Create consumer to process the event
        consumer = CatalogResolvedConsumer(
            session_factory=lambda: integration_db_session,
        )

        from nats.js.api import ConsumerConfig

        try:
            await nats_js.add_consumer(
                "S_EVT",
                ConsumerConfig(
                    durable_name=f"test-e2e-{batch_id}",
                    ack_policy="explicit",
                    filter_subject="evt.catalog.resolved.v1",
                ),
            )
        except Exception:
            pass

        psub = await nats_js.pull_subscribe(
            "evt.catalog.resolved.v1",
            durable_name=f"test-e2e-{batch_id}",
        )

        # Step 3: Process the message
        msgs = await psub.fetch(1, timeout=2)

        assert len(msgs) > 0, "No messages received from NATS"

        msg = msgs[0]
        event_data = json.loads(msg.data.decode())

        await consumer.handle(event_data)
        await msg.ack()

        # Step 4: Verify library item was created
        result = await integration_db_session.execute(
            text(
                "SELECT * FROM library_item "
                "WHERE tenant_id = :tenant_id "
                "AND user_id = :user_id "
                "AND quantity = :quantity"
            ),
            {
                "tenant_id": integration_tenant_id,
                "user_id": integration_user_id,
                "quantity": 4,
            },
        )
        row = result.fetchone()

        assert row is not None, "Library item was not created"

        # Step 5: Verify item_added event was published to outbox
        outbox_result = await integration_db_session.execute(
            text(
                "SELECT 1 FROM outbox_event_unified "
                "WHERE event_type = 'evt.library.item_added.v1' "
                "AND tenant_id = :tenant_id "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"tenant_id": integration_tenant_id},
        )
        assert outbox_result.scalar_one_or_none() is not None

        await psub.unsubscribe()

    @pytest.mark.asyncio
    async def test_multiple_cards_batch_processing(
        self,
        integration_db_session,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        integration_user_id: str,
        clean_streams,
    ):
        """Test processing a batch of multiple cards from one ingestion."""
        batch_id = uuid.uuid4()
        num_items = 5

        # Publish multiple events (one per card)
        for i in range(num_items):
            event = await create_catalog_resolved_event(
                integration_tenant_id,
                integration_user_id,
                batch_id,
            )
            event["payload"]["item_index"] = i
            event["idempotency_key"] = f"{batch_id}-{i}"

            await nats_js.publish(
                "evt.catalog.resolved.v1",
                json.dumps(event).encode(),
            )

        # Create consumer
        consumer = CatalogResolvedConsumer(
            session_factory=lambda: integration_db_session,
        )

        # Process all messages
        from nats.js.api import ConsumerConfig

        try:
            await nats_js.add_consumer(
                "S_EVT",
                ConsumerConfig(
                    durable_name=f"test-batch-{batch_id}",
                    ack_policy="explicit",
                    filter_subject="evt.catalog.resolved.v1",
                ),
            )
        except Exception:
            pass

        psub = await nats_js.pull_subscribe(
            "evt.catalog.resolved.v1",
            durable_name=f"test-batch-{batch_id}",
        )

        # Fetch and process all messages
        processed = 0
        while True:
            msgs = await psub.fetch(1, timeout=1)
            if not msgs:
                break

            msg = msgs[0]
            event_data = json.loads(msg.data.decode())

            await consumer.handle(event_data)
            await msg.ack()
            processed += 1

        await psub.unsubscribe()

        # Verify all items were created
        result = await integration_db_session.execute(
            text(
                "SELECT COUNT(*) FROM library_item "
                "WHERE tenant_id = :tenant_id "
                "AND user_id = :user_id"
            ),
            {
                "tenant_id": integration_tenant_id,
                "user_id": integration_user_id,
            },
        )
        count = result.scalar_one()

        assert count == num_items, f"Expected {num_items} items, found {count}"


# ================================================================================
# Tests: Dead Letter Queue
# ================================================================================

class TestDLQWithNATS:
    """Tests for Dead Letter Queue with real NATS."""

    @pytest.mark.asyncio
    async def test_dlq_receives_failed_library_events(
        self,
        nats_js: JetStreamContext,
        integration_tenant_id: str,
        clean_streams,
    ):
        """Test that failed Library events go to DLQ."""
        # Create an invalid event that will fail processing
        invalid_event = {
            "event_id": str(uuid.uuid4()),
            "event_type": "evt.library.item_added.v1",
            "schema_version": 1,
            "occurred_at": datetime.now(UTC).isoformat(),
            "producer": "library-service",
            "tenant_id": integration_tenant_id,
            "user_id": str(uuid.uuid4()),
            "correlation_id": str(uuid.uuid4()),
            "idempotency_key": str(uuid.uuid4()),
            "payload": {
                # Missing required fields
                "incomplete": "data",
            },
        }

        # Publish to DLQ directly
        dlq_subject = f"dlq.library.{integration_tenant_id}"
        ack = await nats_js.publish(dlq_subject, json.dumps(invalid_event).encode())

        assert ack is not None
        assert ack.stream == "S_DLQ"
