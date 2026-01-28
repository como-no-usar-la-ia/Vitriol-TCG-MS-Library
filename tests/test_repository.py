"""Tests for LibraryRepository."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import LibraryItem, LibraryLocation, UserLibrary
from mtcg_events.types import CardCondition
from library_service.db.repository import LibraryRepository


@pytest.mark.asyncio
async def test_get_or_create_library_creates_new(db_session: AsyncSession) -> None:
    """Test creating a new library."""
    repo = LibraryRepository(db_session)

    library = await repo.get_or_create_library(
        tenant_id="tenant-1",
        user_id="user-1",
    )

    assert library.tenant_id == "tenant-1"
    assert library.user_id == "user-1"
    assert library.name == "My Collection"


@pytest.mark.asyncio
async def test_get_or_create_library_returns_existing(
    db_session: AsyncSession,
    sample_library: UserLibrary,
) -> None:
    """Test returning existing library."""
    repo = LibraryRepository(db_session)

    # Create first
    library1 = await repo.get_or_create_library(
        tenant_id=sample_library.tenant_id,
        user_id=sample_library.user_id,
    )

    # Get same
    library2 = await repo.get_or_create_library(
        tenant_id=sample_library.tenant_id,
        user_id=sample_library.user_id,
    )

    assert library1.id == library2.id


@pytest.mark.asyncio
async def test_create_location(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test creating a location."""
    repo = LibraryRepository(db_session)

    location = await repo.create_location(
        library_id=sample_library.id,
        name="Main Binder",
        location_type="binder",
    )

    assert location.library_id == sample_library.id
    assert location.name == "Main Binder"
    assert location.location_type == "binder"


@pytest.mark.asyncio
async def test_get_locations(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test getting all locations."""
    repo = LibraryRepository(db_session)

    # Create locations
    await repo.create_location(sample_library.id, "Binder 1")
    await repo.create_location(sample_library.id, "Box 1")

    locations = await repo.get_locations(sample_library.id)

    assert len(locations) == 2
    assert [loc.name for loc in locations] == ["Binder 1", "Box 1"]


@pytest.mark.asyncio
async def test_upsert_item_creates_new(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test creating a new library item."""
    repo = LibraryRepository(db_session)
    catalog_item_id = uuid.uuid4()

    item, was_created = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=4,
    )

    assert was_created is True
    assert item.quantity == 4
    assert item.card_name == "Lightning Bolt"
    assert item.catalog_card_id == "scryfall-123"


@pytest.mark.asyncio
async def test_upsert_item_updates_existing(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test updating an existing library item."""
    repo = LibraryRepository(db_session)
    catalog_item_id = uuid.uuid4()

    # First insert
    item1, created1 = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=2,
    )

    assert created1 is True
    assert item1.quantity == 2

    # Second insert with same criteria (should update)
    item2, created2 = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=3,
    )

    assert created2 is False
    assert item2.id == item1.id
    assert item2.quantity == 5  # 2 + 3


@pytest.mark.asyncio
async def test_find_existing_item(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test finding an existing item."""
    repo = LibraryRepository(db_session)
    catalog_item_id = uuid.uuid4()

    # Create item
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=4,
        condition="near_mint",
        language="en",
        is_foil=False,
    )

    # Find it
    found = await repo.find_existing_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        condition="near_mint",
        language="en",
        is_foil=False,
    )

    assert found is not None
    assert found.card_name == "Lightning Bolt"


@pytest.mark.asyncio
async def test_find_existing_item_not_found_by_foil(
    db_session: AsyncSession,
    sample_library: UserLibrary,
) -> None:
    """Test that foil items are separate from non-foil."""
    repo = LibraryRepository(db_session)
    catalog_item_id = uuid.uuid4()

    # Create non-foil item
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=4,
        is_foil=False,
    )

    # Try to find as foil
    found = await repo.find_existing_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        condition="near_mint",
        language="en",
        is_foil=True,  # Different foil status
    )

    assert found is None


@pytest.mark.asyncio
async def test_get_items(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test getting items with pagination."""
    repo = LibraryRepository(db_session)

    # Create items
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-1",
        card_name="Card A",
        quantity=1,
    )
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-2",
        card_name="Card B",
        quantity=2,
    )

    items, total = await repo.get_items(sample_library.id, page=1, limit=10)

    assert total == 2
    assert len(items) == 2


@pytest.mark.asyncio
async def test_get_items_with_search(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test searching items by name."""
    repo = LibraryRepository(db_session)

    # Create items
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-1",
        card_name="Lightning Bolt",
        quantity=1,
    )
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-2",
        card_name="Counterspell",
        quantity=1,
    )

    items, total = await repo.get_items(sample_library.id, search="Bolt")

    assert total == 1
    assert items[0].card_name == "Lightning Bolt"


@pytest.mark.asyncio
async def test_update_item(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test updating an item."""
    repo = LibraryRepository(db_session)

    # Create item
    item, _ = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=4,
    )

    # Update
    updated = await repo.update_item(item.id, quantity=10)

    assert updated is not None
    assert updated.quantity == 10


@pytest.mark.asyncio
async def test_delete_item(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test deleting an item."""
    repo = LibraryRepository(db_session)

    # Create item
    item, _ = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=4,
    )

    # Delete
    deleted = await repo.delete_item(item.id)

    assert deleted is True

    # Verify it's gone
    found = await repo.get_item_by_id(item.id)
    assert found is None


@pytest.mark.asyncio
async def test_create_audit_entry(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test creating an audit entry."""
    repo = LibraryRepository(db_session)

    item, _ = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=4,
    )

    audit = await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=sample_library.id,
        action="added",
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        tenant_id=sample_library.tenant_id,
        user_id=sample_library.user_id,
        source="test",
        new_values={"quantity": 4},
    )

    assert audit.action == "added"
    assert audit.card_name == "Lightning Bolt"
    assert audit.source == "test"


@pytest.mark.asyncio
async def test_get_stats(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test getting library statistics."""
    repo = LibraryRepository(db_session)

    # Create items
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-1",
        card_name="Card A",
        quantity=5,
    )
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-2",
        card_name="Card B",
        quantity=3,
        is_foil=True,
    )

    stats = await repo.get_stats(sample_library.id)

    assert stats["total_items"] == 2
    assert stats["total_cards"] == 8
    assert stats["foil_items"] == 1
