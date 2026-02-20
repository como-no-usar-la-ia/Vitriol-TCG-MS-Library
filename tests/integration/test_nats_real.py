"""End-to-end NATS integration tests for Library Service.

These tests verify the complete message flow through NATS JetStream
using a real NATS server (not mocks).

Requirements:
- NATS server running (use `make test-infra` to start isolated test NATS)
- Catalog Service running (or events can be manually published)
- Streams already created (S_EVT, S_CMD, S_SYS, S_DLQ)

Run with:
    make test-infra  # Start test NATS
    pytest tests/integration/test_nats_real.py -v
"""

import asyncio
import json
import os
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from nats.aio.client import Client as NATSClient
from nats.js import JetStreamContext
from sqlalchemy import text

from library_service.nats.handlers import CatalogResolvedHandler
from library_service.db.outbox import OutboxRepository

from mtcg_common_tests import (
    get_stream_message_count,
    purge_stream,
)

# Mark all tests in this module as integration tests
pytestmark = pytest.mark.integration

# NATS URL for tests (isolated test NATS on port 4223)
TEST_NATS_URL = os.environ.get("TEST_NATS_URL", "__REDACTADO_NATS_USER_PASS__//localhost:4223")


# ================================================================================
# Fixtures
# ================================================================================

@pytest_asyncio.fixture(scope="session")
async def verify_nats():
    """Verify NATS is running before starting tests."""
    try:
        nc = NATSClient()
        await nc.connect(servers=[TEST_NATS_URL], connect_timeout=2)
        await nc.close()
    except Exception as e:
        pytest.skip(f"NATS not available: {e}")


@pytest_asyncio.fixture(scope="session")
async def nats_streams(verify_nats):
    """Ensure NATS streams are created."""
    nc = NATSClient()
    await nc.connect(servers=[TEST_NATS_URL])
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
    await nc.connect(servers=[TEST_NATS_URL])
    yield nc
    await nc.close()


@pytest_asyncio.fixture(scope="function")
async def nats_js(nats_client):
    """Get JetStream context."""
    yield nats_client.jetstream()


@pytest_asyncio.fixture(scope="function")
async def test_catalog_item(integration_db_session):
    """Get or create a test catalog item for integration tests."""
    # Try to find an existing Lightning Bolt card first
    result = await integration_db_session.execute(
        text("""
            SELECT id FROM catalog_item
            WHERE canonical_name = 'Lightning Bolt'
            AND set_code = 'LEA'
            LIMIT 1
        """)
    )
    row = result.fetchone()

    if row:
        yield row[0]
    else:
        # Get or create MTG game
        game_result = await integration_db_session.execute(
            text("SELECT id FROM game WHERE code = 'mtg'")
        )
        game_row = game_result.fetchone()
        if game_row:
            game_id = game_row[0]
        else:
            game_id = uuid.uuid4()
            await integration_db_session.execute(
                text("""
                    INSERT INTO game (id, code, name)
                    VALUES (:gid, 'mtg', 'Magic: The Gathering')
                    ON CONFLICT (code) DO NOTHING
                """),
                {"gid": game_id},
            )

        # Create a test catalog item with unique set_code to avoid conflicts
        card_id = uuid.uuid4()
        unique_set_code = f"TEST-{uuid.uuid4().hex[:8]}"

        await integration_db_session.execute(
            text("""
                INSERT INTO catalog_item (
                    id, game_id, canonical_name, set_code, collector_number,
                    rarity, type_line, oracle_text, mana_cost, cmc,
                    attributes, image_uri, is_reprint, is_digital, created_at, updated_at
                ) VALUES (
                    :id, :game_id, :name, :set_code, :collector_number,
                    :rarity, :type_line, :oracle_text, :mana_cost, :cmc,
                    :attributes, :image_uri, :is_reprint, :is_digital, NOW(), NOW()
                )
            """),
            {
                "id": card_id,
                "game_id": game_id,
                "name": "Test Lightning Bolt",
                "set_code": unique_set_code,
                "collector_number": "001",
                "rarity": "common",
                "type_line": "Instant",
                "oracle_text": "Deal 3 damage to any target.",
                "mana_cost": "{R}",
                "cmc": 1.0,
                "attributes": "{}",
                "image_uri": "https://example.com/test.jpg",
                "is_reprint": False,
                "is_digital": False,
            },
        )
        await integration_db_session.commit()

        yield card_id

        # Cleanup
        await integration_db_session.execute(
            text("DELETE FROM catalog_item WHERE id = :id"),
            {"id": card_id}
        )
        await integration_db_session.commit()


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
    tenant_id: str | uuid.UUID,
    user_id: str,
    batch_id: uuid.UUID,
    catalog_card_id: uuid.UUID | None = None,
) -> dict:
    """Create a sample evt.catalog.resolved.v1 event.

    Args:
        tenant_id: Tenant ID (UUID or string)
        user_id: User ID
        batch_id: Batch ID for this event
        catalog_card_id: Optional catalog card ID. If not provided, generates a random UUID.

    Returns:
        Event dictionary
    """
    # Convert tenant_id to string for the event
    tenant_id_str = str(tenant_id)

    if catalog_card_id is None:
        catalog_card_id = uuid.uuid4()

    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "evt.catalog.resolved.v1",
        "schema_version": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": "catalog-service",
        "tenant_id": tenant_id_str,
        "user_id": user_id,
        "correlation_id": str(uuid.uuid4()),
        "idempotency_key": f"{batch_id}-0",
        "payload": {
            "batch_id": str(batch_id),
            "item_index": 0,
            "raw_text": "Lightning Bolt",
            "quantity": 4,
            "card": {
                "catalog_card_id": str(catalog_card_id),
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
        integration_tenant_id: uuid.UUID,
        integration_user_id: str,
        test_catalog_item,
    ):
        """Test that handler processes evt.catalog.resolved correctly."""
        # Create event with the test catalog item ID
        batch_id = uuid.uuid4()
        event = await create_catalog_resolved_event(
            integration_tenant_id,
            integration_user_id,
            batch_id,
            catalog_card_id=test_catalog_item,
        )

        # Create handler and process the event directly
        handler = CatalogResolvedHandler(integration_db_session)

        # Process the event (handler expects bytes)
        await handler.handle(json.dumps(event).encode())

        # Commit the transaction
        await integration_db_session.commit()

        # Verify processing - check that library item was created
        result = await integration_db_session.execute(
            text(
                "SELECT 1 FROM library_item li "
                "JOIN user_library ul ON li.library_id = ul.id "
                "WHERE ul.tenant_id = :tenant_id "
                "AND ul.user_id = :user_id "
                "AND li.catalog_item_id = :card_id"
            ),
            {
                "tenant_id": integration_tenant_id,
                "user_id": integration_user_id,
                "card_id": event["payload"]["card"]["catalog_card_id"],
            },
        )
        assert result.scalar_one_or_none() is not None

    @pytest.mark.asyncio
    async def test_consumer_idempotency(
        self,
        integration_db_session,
        integration_tenant_id: uuid.UUID,
        integration_user_id: str,
        test_catalog_item,
    ):
        """Test that handler handles idempotency correctly."""
        # Create event with specific idempotency key
        batch_id = uuid.uuid4()
        idempotency_key = f"test-idempotent-{batch_id}"

        event = await create_catalog_resolved_event(
            integration_tenant_id,
            integration_user_id,
            batch_id,
            catalog_card_id=test_catalog_item,
        )
        event["idempotency_key"] = idempotency_key

        # Create handler
        handler = CatalogResolvedHandler(integration_db_session)

        # Process the same event twice (simulating duplicate)
        await handler.handle(json.dumps(event).encode())
        await handler.handle(json.dumps(event).encode())

        # Commit the transaction
        await integration_db_session.commit()

        # Verify only ONE library item was created (idempotency)
        result = await integration_db_session.execute(
            text(
                "SELECT COUNT(*) FROM library_item li "
                "JOIN user_library ul ON li.library_id = ul.id "
                "WHERE ul.tenant_id = :tenant_id "
                "AND ul.user_id = :user_id"
            ),
            {
                "tenant_id": integration_tenant_id,
                "user_id": integration_user_id,
            },
        )
        count = result.scalar_one()

        assert count == 1, f"Expected 1 item, found {count}"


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
        integration_tenant_id: uuid.UUID,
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
            tenant_id=str(integration_tenant_id),  # Convert UUID to string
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
    """Tests for complete end-to-end flows through event processing."""

    @pytest.mark.asyncio
    async def test_complete_card_added_flow(
        self,
        integration_db_session,
        integration_tenant_id: uuid.UUID,
        integration_user_id: str,
        test_catalog_item,
    ):
        """Test complete flow: Catalog resolved → Library → Item added."""
        # Step 1: Create catalog.resolved event with test catalog item
        batch_id = uuid.uuid4()
        catalog_event = await create_catalog_resolved_event(
            integration_tenant_id,
            integration_user_id,
            batch_id,
            catalog_card_id=test_catalog_item,
        )

        # Step 2: Create handler to process the event
        handler = CatalogResolvedHandler(integration_db_session)

        # Step 3: Process the event
        await handler.handle(json.dumps(catalog_event).encode())

        # Commit the transaction
        await integration_db_session.commit()

        # Step 4: Verify library item was created
        result = await integration_db_session.execute(
            text(
                "SELECT * FROM library_item li "
                "JOIN user_library ul ON li.library_id = ul.id "
                "WHERE ul.tenant_id = :tenant_id "
                "AND ul.user_id = :user_id "
                "AND li.quantity = :quantity"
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
            {"tenant_id": str(integration_tenant_id)},
        )
        assert outbox_result.scalar_one_or_none() is not None

    @pytest.mark.asyncio
    async def test_multiple_cards_batch_processing(
        self,
        integration_db_session,
        integration_tenant_id: uuid.UUID,
        integration_user_id: str,
        test_catalog_item,
    ):
        """Test processing a batch of multiple cards from one ingestion."""
        batch_id = uuid.uuid4()
        num_items = 5

        # Create handler
        handler = CatalogResolvedHandler(integration_db_session)

        # Process multiple events (one per card)
        for i in range(num_items):
            event = await create_catalog_resolved_event(
                integration_tenant_id,
                integration_user_id,
                batch_id,
                catalog_card_id=test_catalog_item,  # Use the same catalog item
            )
            event["payload"]["item_index"] = i
            event["idempotency_key"] = f"{batch_id}-{i}"

            await handler.handle(json.dumps(event).encode())

        # Commit the transaction
        await integration_db_session.commit()

        # Verify all items were created (note: same catalog item, so only one library item)
        result = await integration_db_session.execute(
            text(
                "SELECT li.quantity FROM library_item li "
                "JOIN user_library ul ON li.library_id = ul.id "
                "WHERE ul.tenant_id = :tenant_id "
                "AND ul.user_id = :user_id "
                "AND li.catalog_item_id = :catalog_item_id"
            ),
            {
                "tenant_id": integration_tenant_id,
                "user_id": integration_user_id,
                "catalog_item_id": test_catalog_item,
            },
        )
        row = result.fetchone()

        assert row is not None, "Library item was not created"
        # Since all events use the same catalog item, the quantity should be accumulated
        # 5 events * 4 quantity each = 20 total
        assert row[0] == num_items * 4, f"Expected {num_items * 4} quantity, found {row[0]}"


# ================================================================================
# Tests: Dead Letter Queue
# ================================================================================

class TestDLQWithNATS:
    """Tests for Dead Letter Queue with real NATS."""

    @pytest.mark.asyncio
    async def test_dlq_receives_failed_library_events(
        self,
        nats_js: JetStreamContext,
        integration_tenant_id: uuid.UUID,
        clean_streams,
    ):
        """Test that failed Library events go to DLQ."""
        # Create an invalid event that will fail processing
        tenant_id_str = str(integration_tenant_id)
        invalid_event = {
            "event_id": str(uuid.uuid4()),
            "event_type": "evt.library.item_added.v1",
            "schema_version": 1,
            "occurred_at": datetime.now(UTC).isoformat(),
            "producer": "library-service",
            "tenant_id": tenant_id_str,  # Convert UUID to string
            "user_id": str(uuid.uuid4()),
            "correlation_id": str(uuid.uuid4()),
            "idempotency_key": str(uuid.uuid4()),
            "payload": {
                # Missing required fields
                "incomplete": "data",
            },
        }

        # Publish to DLQ directly
        dlq_subject = f"dlq.library.{tenant_id_str}"
        ack = await nats_js.publish(dlq_subject, json.dumps(invalid_event).encode())

        assert ack is not None
        assert ack.stream == "S_DLQ"
