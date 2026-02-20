"""Integration tests for real database workflows in Library Service.

These tests use a real PostgreSQL database to verify complete
library management workflows.
"""

import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from library_service.db.models import AuditAction
from library_service.db.repository import LibraryRepository
from library_service.nats.handlers import CatalogResolvedHandler


async def _ensure_catalog_item_for_event(
    session,
    catalog_card_id: str,
    name: str,
    set_code: str = "TST",
    collector_number: str = "001",
    rarity: str = "common",
) -> uuid.UUID:
    """Ensure a catalog item exists for the given catalog_card_id.

    The handler generates catalog_item_id using uuid5(NAMESPACE_DNS, catalog_card_id),
    so we need to create the item with that exact ID.
    """
    from catalog_service.db.models import CatalogItem, Game
    import hashlib

    # Generate the same ID the handler will use
    catalog_item_id = uuid.uuid5(uuid.NAMESPACE_DNS, catalog_card_id)

    # Check if it already exists
    result = await session.execute(
        text("SELECT id FROM catalog_item WHERE id = :cid"),
        {"cid": str(catalog_item_id)}
    )
    if result.first() is not None:
        return catalog_item_id

    # Get or create MTG game
    result = await session.execute(
        text("SELECT id FROM game WHERE code = 'mtg'")
    )
    game_row = result.first()
    if game_row:
        game_id = uuid.UUID(str(game_row[0]))
    else:
        game = Game(name="Magic: The Gathering", code="mtg")
        session.add(game)
        await session.flush()
        game_id = game.id

    # Use unique collector number
    name_hash = hashlib.md5(catalog_card_id.encode()).hexdigest()[:4]
    unique_collector_number = f"{collector_number}-{name_hash}"

    # Create catalog item with the exact ID and TEST- prefix
    catalog_item = CatalogItem(
        id=catalog_item_id,  # Use the exact ID the handler expects
        game_id=game_id,
        canonical_name=name,
        set_code=f"TEST-{set_code}",  # Use TEST- prefix
        collector_number=unique_collector_number,
        rarity=rarity,
        attributes={},
    )
    session.add(catalog_item)
    await session.flush()

    return catalog_item_id


async def _create_test_catalog_item(
    session,
    name: str,
    set_code: str = "TST",
    collector_number: str = "001",
    rarity: str = "common",
    colors: list[str] | None = None,
    price_usd: str | None = None,
) -> uuid.UUID:
    """Helper to create a test catalog item.

    Returns the catalog_item_id.
    """
    from catalog_service.db.models import CatalogItem, Game

    # Get or create MTG game
    result = await session.execute(
        text("SELECT id FROM game WHERE code = 'mtg'")
    )
    game_row = result.first()
    if game_row:
        game_id = uuid.UUID(str(game_row[0]))
    else:
        game = Game(name="Magic: The Gathering", code="mtg")
        session.add(game)
        await session.flush()
        game_id = game.id

    # Build attributes
    attributes = {}
    if colors:
        attributes["color_identity"] = colors
    if price_usd:
        attributes["prices"] = {"usd": price_usd}

    # Use unique collector number to avoid conflicts
    # Generate unique suffix based on name hash
    import hashlib
    name_hash = hashlib.md5(name.encode()).hexdigest()[:4]
    unique_collector_number = f"{collector_number}-{name_hash}"

    # Create catalog item with TEST- prefix for easy cleanup
    catalog_item = CatalogItem(
        game_id=game_id,
        canonical_name=name,
        set_code=f"TEST-{set_code}",  # Use TEST- prefix
        collector_number=unique_collector_number,
        rarity=rarity,
        attributes=attributes or {},
    )
    session.add(catalog_item)
    await session.flush()

    return catalog_item.id


@pytest.mark.asyncio
async def test_library_item_full_lifecycle(
    integration_db_session,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
    integration_cleanup_library_data,
):
    """Test complete lifecycle of a library item: create -> read -> update -> delete."""

    repo = LibraryRepository(integration_db_session)

    # Step 1: Create library
    library = await repo.get_or_create_library(
        tenant_id=integration_tenant_id,
        user_id=integration_user_id,
    )
    await integration_db_session.commit()

    assert library is not None
    assert library.tenant_id == integration_tenant_id
    assert library.user_id == integration_user_id

    # Step 2: Create catalog item and add to library
    catalog_item_id = await _create_test_catalog_item(
        integration_db_session,
        name="Forest",
        set_code="5ED",
        collector_number="282",
        rarity="common",
    )
    await integration_db_session.commit()

    item, was_created = await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=catalog_item_id,
        quantity=4,
        condition="near_mint",
        language="en",
        is_foil=False,
    )
    await integration_db_session.commit()

    assert was_created is True
    assert item.quantity == 4
    assert item.catalog_item_id == catalog_item_id

    # Step 3: Read item back
    items, total = await repo.get_items(library_id=library.id)
    assert total == 1
    assert items[0].id == item.id

    # Step 4: Update item (add more quantity)
    updated_item, was_updated = await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=catalog_item_id,
        quantity=3,  # Adding 3 more
        condition="near_mint",
        language="en",
        is_foil=False,
    )
    await integration_db_session.commit()

    assert was_updated is False  # Was not created new, just updated
    assert updated_item.quantity == 7  # 4 + 3

    # Step 5: Delete item
    await repo.delete_item(item.id)
    await integration_db_session.commit()

    # Verify deletion
    items, total = await repo.get_items(library_id=library.id)
    assert total == 0


@pytest.mark.asyncio
async def test_library_locations_workflow(
    integration_db_session,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
    integration_cleanup_library_data,
):
    """Test complete locations workflow: create -> list -> update -> delete."""

    repo = LibraryRepository(integration_db_session)

    # Get or create library
    library = await repo.get_or_create_library(
        tenant_id=integration_tenant_id,
        user_id=integration_user_id,
    )
    await integration_db_session.commit()

    # Create a location
    location = await repo.create_location(
        library_id=library.id,
        name="Trade Binder",
        description="Cards for trading",
    )
    await integration_db_session.commit()

    assert location.name == "Trade Binder"

    # List locations
    locations = await repo.get_locations(library_id=library.id)
    assert len(locations) >= 1
    assert any(l.id == location.id for l in locations)

    # Update location
    updated = await repo.update_location(
        location_id=location.id,
        name="Updated Binder",
        description="Updated description",
    )
    await integration_db_session.commit()

    assert updated.name == "Updated Binder"
    assert updated.description == "Updated description"

    # Add item to location
    catalog_item_id = await _create_test_catalog_item(
        integration_db_session,
        name="Lightning Bolt",
        set_code="2XM",
        collector_number="135",
        rarity="uncommon",
        colors=["R"],
        price_usd="1.00",
    )
    await integration_db_session.commit()

    item, _ = await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=catalog_item_id,
        quantity=2,
        condition="near_mint",
        language="en",
        is_foil=False,
        location_id=location.id,
    )
    await integration_db_session.commit()

    assert item.location_id == location.id

    # Get items in location
    location_items, total = await repo.get_items_by_location(
        library_id=library.id,
        location_id=location.id,
    )
    assert total >= 1
    assert any(li.id == item.id for li in location_items)

    # Get location stats
    stats = await repo.get_location_stats(location_id=location.id)
    assert stats["total_items"] >= 1
    assert stats["total_cards"] >= 2

    # Update item - move to no location
    updated_item = await repo.update_item(
        item_id=item.id,
        location_id=None,
    )
    await integration_db_session.commit()

    # Refresh to verify
    await integration_db_session.refresh(item)
    assert item.location_id is None

    # Delete location (should work now that item is unlocated)
    deleted = await repo.delete_location(location.id)
    await integration_db_session.commit()

    assert deleted is True

    # Verify deletion
    locations = await repo.get_locations(library_id=library.id)
    assert not any(l.id == location.id for l in locations)


@pytest.mark.asyncio
async def test_catalog_resolved_event_processing(
    integration_db_session,
    sample_catalog_resolved_event_data: dict,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
    integration_cleanup_library_data,
):
    """Test processing of catalog resolved event through handler."""

    # Create catalog item for the event's card
    card_data = sample_catalog_resolved_event_data["payload"]["card"]
    await _ensure_catalog_item_for_event(
        integration_db_session,
        catalog_card_id=card_data["catalog_card_id"],
        name=card_data["name"],
        set_code=card_data.get("set_code", "TST"),
        collector_number=card_data.get("collector_number", "001"),
        rarity=card_data.get("rarity", "common"),
    )
    await integration_db_session.commit()

    handler = CatalogResolvedHandler(integration_db_session)

    # Handle the event
    await handler.handle(json.dumps(sample_catalog_resolved_event_data).encode())
    await integration_db_session.commit()

    # Verify library was created
    repo = LibraryRepository(integration_db_session)
    library = await repo.get_or_create_library(
        tenant_id=integration_tenant_id,
        user_id=integration_user_id,
    )

    assert library is not None

    # Verify item was added
    items, total = await repo.get_items(library_id=library.id)
    assert total == 1
    assert items[0].quantity == 4

    # Verify audit entry
    audit_log = await repo.get_audit_log(library_id=library.id, limit=10)
    assert len(audit_log) >= 1
    assert audit_log[0].action == AuditAction.ADDED.value  # 0 = added
    assert audit_log[0].actor == "catalog-service"

    # Verify outbox event was created
    from library_service.db.outbox import OutboxRepository
    outbox_repo = OutboxRepository(integration_db_session)
    unpublished = await outbox_repo.get_unpublished(limit=10)

    # Should have at least our event
    library_events = [
        e for e in unpublished
        if e.service_name == "library" and e.event_type == "evt.library.item_added.v1"
    ]
    assert len(library_events) >= 1

    # Verify processed event tracking
    from library_service.db.processed import ProcessedEventRepository
    processed_repo = ProcessedEventRepository(integration_db_session)
    event_id = sample_catalog_resolved_event_data["event_id"]
    is_processed = await processed_repo.is_processed(event_id, "library-service")
    assert is_processed is True


@pytest.mark.asyncio
async def test_quantity_accumulation_for_same_card(
    integration_db_session,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
    integration_cleanup_library_data,
):
    """Test that multiple events for the same card accumulate quantity."""

    repo = LibraryRepository(integration_db_session)

    # Get library
    library = await repo.get_or_create_library(
        tenant_id=integration_tenant_id,
        user_id=integration_user_id,
    )
    await integration_db_session.commit()

    # Create catalog item
    catalog_item_id = await _create_test_catalog_item(
        integration_db_session,
        name="Accumulation Test Card",
        set_code="TST",
        collector_number="001",
        rarity="common",
    )
    await integration_db_session.commit()

    # Add first batch
    item1, created1 = await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=catalog_item_id,
        quantity=4,
        condition="near_mint",
        language="en",
        is_foil=False,
    )
    await integration_db_session.commit()

    assert created1 is True
    assert item1.quantity == 4

    # Add second batch (same card)
    item2, created2 = await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=catalog_item_id,
        quantity=3,
        condition="near_mint",
        language="en",
        is_foil=False,
    )
    await integration_db_session.commit()

    assert created2 is False
    assert item2.quantity == 7  # 4 + 3

    # Verify only one item exists
    items, total = await repo.get_items(library_id=library.id)
    assert total == 1
    assert items[0].quantity == 7


@pytest.mark.asyncio
async def test_library_statistics_aggregation(
    integration_db_session,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
    integration_cleanup_library_data,
):
    """Test that library statistics are correctly calculated."""

    repo = LibraryRepository(integration_db_session)

    # Get library
    library = await repo.get_or_create_library(
        tenant_id=integration_tenant_id,
        user_id=integration_user_id,
    )
    await integration_db_session.commit()

    # Add multiple items with different properties
    for i in range(3):
        catalog_item_id = await _create_test_catalog_item(
            integration_db_session,
            name=f"Stats Test Card {i}",
            set_code="TST",
            collector_number=str(i).zfill(3),
            rarity="common",
        )
        await integration_db_session.commit()

        await repo.upsert_item(
            library_id=library.id,
            catalog_item_id=catalog_item_id,
            quantity=4,
            condition="near_mint",
            language="en",
            is_foil=False,
        )
    await integration_db_session.commit()

    # Get stats
    stats = await repo.get_stats(library.id)

    assert stats["total_items"] == 3
    assert stats["total_cards"] == 12  # 4 + 4 + 4
    assert stats["foil_items"] == 0


@pytest.mark.asyncio
async def test_library_search_and_filtering(
    integration_db_session,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
    integration_cleanup_library_data,
):
    """Test library item search and filtering functionality."""

    repo = LibraryRepository(integration_db_session)

    # Get library
    library = await repo.get_or_create_library(
        tenant_id=integration_tenant_id,
        user_id=integration_user_id,
    )
    await integration_db_session.commit()

    # Create catalog items for search
    bolt_id = await _create_test_catalog_item(
        integration_db_session,
        name="Lightning Bolt",
        set_code="A25",
        collector_number="141",
        rarity="uncommon",
        colors=["R"],
    )
    strike_id = await _create_test_catalog_item(
        integration_db_session,
        name="Lightning Strike",
        set_code="10E",
        collector_number="1",
        rarity="uncommon",
        colors=["R"],
    )
    await integration_db_session.commit()

    # Add library items
    await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=bolt_id,
        quantity=1,
        condition="near_mint",
        language="en",
        is_foil=False,
    )
    await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=strike_id,
        quantity=1,
        condition="near_mint",
        language="en",
        is_foil=False,
    )
    await integration_db_session.commit()

    # Search for "Bolt" - should find Lightning Bolt via catalog join
    bolt_items, bolt_total = await repo.get_items(
        library_id=library.id,
        search="Bolt",
    )
    assert bolt_total == 1  # Only Lightning Bolt

    # Search for "Lightning" - should find both via catalog join
    lightning_items, lightning_total = await repo.get_items(
        library_id=library.id,
        search="Lightning",
    )
    assert lightning_total == 2  # Both Lightning cards


@pytest.mark.asyncio
async def test_library_data_isolation_by_tenant(
    integration_db_session,
    integration_cleanup_library_data,
):
    """Test that data is properly isolated by tenant_id."""

    # Create two different tenants as UUIDs
    tenant1_id = uuid.uuid4()
    tenant2_id = uuid.uuid4()
    user_id = f"isolation-user-{uuid.uuid4()}"

    # Create tenants in database first
    from sqlalchemy import text
    await integration_db_session.execute(text("""
        INSERT INTO tenant (id, code, name, is_active)
        VALUES (:tid, :code, :name, true)
        ON CONFLICT (id) DO NOTHING
    """), {"tid": str(tenant1_id), "code": f"iso1-{tenant1_id.hex[:8]}", "name": "Isolation Tenant 1"})
    await integration_db_session.execute(text("""
        INSERT INTO tenant (id, code, name, is_active)
        VALUES (:tid, :code, :name, true)
        ON CONFLICT (id) DO NOTHING
    """), {"tid": str(tenant2_id), "code": f"iso2-{tenant2_id.hex[:8]}", "name": "Isolation Tenant 2"})
    await integration_db_session.commit()

    repo = LibraryRepository(integration_db_session)

    # Create library for tenant 1
    library1 = await repo.get_or_create_library(
        tenant_id=tenant1_id,
        user_id=user_id,
    )
    await integration_db_session.commit()

    # Add item to tenant 1's library
    catalog_item_id = await _create_test_catalog_item(
        integration_db_session,
        name="Isolation Test Card",
        set_code="TST",
        collector_number="001",
        rarity="common",
    )
    await integration_db_session.commit()

    await repo.upsert_item(
        library_id=library1.id,
        catalog_item_id=catalog_item_id,
        quantity=5,
        condition="near_mint",
        language="en",
        is_foil=False,
    )
    await integration_db_session.commit()

    # Create library for tenant 2
    library2 = await repo.get_or_create_library(
        tenant_id=tenant2_id,
        user_id=user_id,
    )
    await integration_db_session.commit()

    # Verify tenant 2's library is empty (different from tenant 1)
    items2, total2 = await repo.get_items(library_id=library2.id)
    assert total2 == 0

    # Verify tenant 1 has the item
    items1, total1 = await repo.get_items(library_id=library1.id)
    assert total1 == 1
    assert items1[0].quantity == 5

    # Cleanup both tenants
    from sqlalchemy import delete
    from library_service.db.models import UserLibrary, LibraryItem

    await integration_db_session.execute(
        delete(LibraryItem).where(LibraryItem.library_id == library1.id)
    )
    await integration_db_session.execute(
        delete(LibraryItem).where(LibraryItem.library_id == library2.id)
    )
    await integration_db_session.execute(
        delete(UserLibrary).where(UserLibrary.id.in_([library1.id, library2.id]))
    )
    await integration_db_session.commit()
