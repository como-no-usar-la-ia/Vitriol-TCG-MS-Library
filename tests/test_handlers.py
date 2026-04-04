"""Tests for NATS event handlers."""

import json
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import AuditAction, LibraryItem
from library_service.db.repository import LibraryRepository
from library_service.nats.handlers import CatalogResolvedHandler, CONSUMER_NAME


@pytest.mark.asyncio
async def test_handle_catalog_resolved_creates_item(
    db_session: AsyncSession,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that catalog resolved event creates a library item."""
    handler = CatalogResolvedHandler(db_session)

    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Verify item was created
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
async def test_handle_is_idempotent(
    db_session: AsyncSession,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that handling the same event twice is idempotent."""
    handler = CatalogResolvedHandler(db_session)

    # First time
    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Second time (should skip due to idempotency)
    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Verify only one item was created
    repo = LibraryRepository(db_session)
    tenant_id = uuid.UUID(sample_catalog_resolved_event["tenant_id"])
    library = await repo.get_or_create_library(
        tenant_id=tenant_id,
        user_id=sample_catalog_resolved_event["user_id"],
    )

    items, total = await repo.get_items(library_id=library.id)

    assert total == 1


@pytest.mark.asyncio
async def test_handle_creates_audit_entry(
    db_session: AsyncSession,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that handling creates an audit entry."""
    from library_service.db.models import AuditAction

    handler = CatalogResolvedHandler(db_session)

    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Verify audit entry
    repo = LibraryRepository(db_session)
    tenant_id = uuid.UUID(sample_catalog_resolved_event["tenant_id"])
    library = await repo.get_or_create_library(
        tenant_id=tenant_id,
        user_id=sample_catalog_resolved_event["user_id"],
    )

    audit_log = await repo.get_audit_log(library_id=library.id, limit=10)

    assert len(audit_log) == 1

    # Check delta contains card_name from event payload
    expected_card_name = sample_catalog_resolved_event["payload"]["card"]["name"]
    assert audit_log[0].delta["card_name"] == expected_card_name

    # Verify action is a valid audit action (0=added, 1=updated)
    assert audit_log[0].action in {AuditAction.ADDED.value, AuditAction.UPDATED.value}

    # Verify actor (this is a constant from the handler)
    assert audit_log[0].actor == "catalog-service"

    # Verify correlation_id matches event
    assert audit_log[0].correlation_id == sample_catalog_resolved_event["correlation_id"]


@pytest.mark.asyncio
async def test_handle_accumulates_quantity(
    db_session: AsyncSession,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that multiple events for the same card accumulate quantity."""
    handler = CatalogResolvedHandler(db_session)

    # First event
    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Second event for same card
    event2 = sample_catalog_resolved_event.copy()
    event2["event_id"] = str(uuid.uuid4())  # Generate new valid UUID
    event2["payload"]["batch_id"] = str(uuid.uuid4())  # Different batch
    await handler.handle(json.dumps(event2).encode())
    await db_session.commit()

    # Verify quantity accumulated
    repo = LibraryRepository(db_session)
    tenant_id = uuid.UUID(sample_catalog_resolved_event["tenant_id"])
    library = await repo.get_or_create_library(
        tenant_id=tenant_id,
        user_id=sample_catalog_resolved_event["user_id"],
    )

    items, total = await repo.get_items(library_id=library.id)

    assert total == 1
    assert items[0].quantity == 8  # 4 + 4


@pytest.mark.asyncio
async def test_handle_creates_outbox_events(
    db_session: AsyncSession,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that handling creates outbox events."""
    from library_service.db.outbox import OutboxRepository

    handler = CatalogResolvedHandler(db_session)

    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    outbox_repo = OutboxRepository(db_session)
    events = await outbox_repo.get_unpublished(limit=10)

    assert len(events) >= 1
    item_added = next((e for e in events if e.event_type == "evt.library.item_added.v1"), None)
    assert item_added is not None, "No se encontró evento 'evt.library.item_added.v1' en outbox"
    assert item_added.service_name == "library"


@pytest.mark.asyncio
async def test_handle_marks_event_processed(
    db_session: AsyncSession,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that events are marked as processed."""
    from library_service.db.processed import ProcessedEventRepository

    handler = CatalogResolvedHandler(db_session)

    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Verify marked as processed
    processed_repo = ProcessedEventRepository(db_session)
    is_processed = await processed_repo.is_processed(
        sample_catalog_resolved_event["event_id"],
        CONSUMER_NAME,
    )

    assert is_processed is True


@pytest.mark.asyncio
async def test_handle_invalid_event_raises_error(
    db_session: AsyncSession,
) -> None:
    """Test that invalid event data raises an error."""
    handler = CatalogResolvedHandler(db_session)

    with pytest.raises(Exception):
        await handler.handle(b"invalid json data")


@pytest.mark.asyncio
async def test_handle_creates_library_if_not_exists(
    db_session: AsyncSession,
    sample_catalog_resolved_event: dict,
) -> None:
    """Test that a new library is created if it doesn't exist."""
    from library_service.db.models import UserLibrary
    from sqlalchemy import select

    handler = CatalogResolvedHandler(db_session)
    tenant_id = uuid.UUID(sample_catalog_resolved_event["tenant_id"])

    # Verify library doesn't exist yet
    result = await db_session.execute(
        select(UserLibrary).where(
            UserLibrary.tenant_id == tenant_id,
            UserLibrary.user_id == sample_catalog_resolved_event["user_id"],
        )
    )
    assert result.scalar_one_or_none() is None

    # Handle event
    await handler.handle(json.dumps(sample_catalog_resolved_event).encode())
    await db_session.commit()

    # Verify library was created
    result = await db_session.execute(
        select(UserLibrary).where(
            UserLibrary.tenant_id == tenant_id,
            UserLibrary.user_id == sample_catalog_resolved_event["user_id"],
        )
    )
    library = result.scalar_one()
    assert library is not None
    assert library.name == "My Collection"
