"""Tests for LibraryRepository."""

import logging
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import LibraryItem, LibraryLocation, UserLibrary
from mtcg_events.types import CardCondition
from library_service.db.repository import LibraryRepository


async def _insert_tenant(db_session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Insert a tenant row directly (FK requirement for libraries)."""
    from sqlalchemy import text

    await db_session.execute(text("""
        INSERT INTO tenant (id, code, name, is_active)
        VALUES (:tid, :code, :name, true)
    """), {"tid": str(tenant_id), "code": f"test-{tenant_id.hex[:8]}", "name": "Test Tenant"})


@pytest.mark.asyncio
async def test_get_or_create_library_creates_new(db_session: AsyncSession) -> None:
    """Test creating a new library."""
    from sqlalchemy import text

    repo = LibraryRepository(db_session)

    # Create a tenant first
    tenant_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO tenant (id, code, name, is_active)
        VALUES (:tid, :code, :name, true)
    """), {"tid": str(tenant_id), "code": f"test-{tenant_id.hex[:8]}", "name": "Test Tenant"})

    library = await repo.get_or_create_library(
        tenant_id=tenant_id,
        user_id="user-1",
    )

    assert library.tenant_id == tenant_id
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
async def test_get_or_create_library_warns_when_user_has_libraries_in_other_tenants(
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """User con biblioteca en tenant A pide en tenant B: se crea y emite WARN de mismatch."""
    repo = LibraryRepository(db_session)
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    await _insert_tenant(db_session, tenant_a)
    await _insert_tenant(db_session, tenant_b)

    with caplog.at_level(logging.WARNING):
        await repo.get_or_create_library(tenant_id=tenant_a, user_id="multi-tenant-user")

    caplog.clear()

    library_b = await repo.get_or_create_library(tenant_id=tenant_b, user_id="multi-tenant-user")

    assert library_b.tenant_id == tenant_b
    assert library_b.user_id == "multi-tenant-user"
    mismatch_records = [r for r in caplog.records if "Identity mismatch" in r.getMessage()]
    assert len(mismatch_records) == 1
    record = mismatch_records[0]
    assert record.levelno == logging.WARNING
    assert record.user_id == "multi-tenant-user"
    assert record.existing_tenants == [str(tenant_a)]
    assert record.tenant_id == str(tenant_b)


@pytest.mark.asyncio
async def test_get_or_create_library_no_mismatch_warning_for_user_without_libraries(
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """User sin bibliotecas previas: se crea sin WARN de mismatch."""
    repo = LibraryRepository(db_session)
    tenant_id = uuid.uuid4()
    await _insert_tenant(db_session, tenant_id)

    with caplog.at_level(logging.WARNING):
        library = await repo.get_or_create_library(tenant_id=tenant_id, user_id="fresh-user")

    assert library.tenant_id == tenant_id
    assert library.user_id == "fresh-user"
    assert not [r for r in caplog.records if "Identity mismatch" in r.getMessage()]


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
        quantity=4,
    )

    assert was_created is True
    assert item.quantity == 4
    assert item.catalog_item_id == catalog_item_id


@pytest.mark.asyncio
async def test_upsert_item_updates_existing(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test updating an existing library item."""
    repo = LibraryRepository(db_session)
    catalog_item_id = uuid.uuid4()

    # First insert
    item1, created1 = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        quantity=2,
    )

    assert created1 is True
    assert item1.quantity == 2

    # Second insert with same criteria (should update)
    item2, created2 = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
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
    assert found.catalog_item_id == catalog_item_id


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
        quantity=1,
    )
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=2,
    )

    items, total = await repo.get_items(sample_library.id, page=1, limit=10)

    assert total == 2
    assert len(items) == 2


@pytest.mark.asyncio
async def test_get_items_with_tags(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test items with tags."""
    repo = LibraryRepository(db_session)

    catalog_item_id = uuid.uuid4()
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        quantity=1,
        tags=["red", "aggressive"],
    )

    items, total = await repo.get_items(sample_library.id)

    assert total == 1
    assert items[0].tags == ["red", "aggressive"]


@pytest.mark.asyncio
async def test_update_item(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test updating an item."""
    repo = LibraryRepository(db_session)

    # Create item
    item, _ = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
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
        quantity=4,
    )

    audit = await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=sample_library.id,
        action="added",
        delta={"quantity": 4, "catalog_item_id": str(item.catalog_item_id)},
        actor="test-user",
    )

    assert audit.action == 0  # AuditAction.ADDED.value
    assert audit.actor == "test-user"


@pytest.mark.asyncio
async def test_get_stats(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """Test getting library statistics."""
    repo = LibraryRepository(db_session)

    # Create items
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=5,
    )
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=3,
        is_foil=True,
    )

    stats = await repo.get_stats(sample_library.id)

    assert stats["total_items"] == 2
    assert stats["total_cards"] == 8
    assert stats["foil_items"] == 1
    assert "color_breakdown" in stats
    assert "type_breakdown" in stats
    assert "set_breakdown" in stats


from .conftest import catalog_required  # noqa: E402


@catalog_required
@pytest.mark.asyncio
async def test_get_stats_breakdown(
    db_session: AsyncSession,
    sample_library: UserLibrary,
) -> None:
    """color_breakdown, type_breakdown y set_breakdown se calculan cuando catalog está disponible."""
    from library_service.db.models import LibraryItem
    from mtcg_common.db.catalog import CatalogItem
    from sqlalchemy import text as sa_text

    result = await db_session.execute(sa_text("SELECT id FROM game WHERE code = 'mtg'"))
    game_id = result.scalar_one()

    creature = CatalogItem(
        game_id=game_id,
        canonical_name="Test Creature",
        set_code="tst",
        set_name="Test Set",
        collector_number="1",
        rarity="common",
        type_line="Creature — Human",
        attributes={"color_identity": ["W", "U"]},
    )
    instant = CatalogItem(
        game_id=game_id,
        canonical_name="Test Instant",
        set_code="tst",
        set_name="Test Set",
        collector_number="2",
        rarity="common",
        type_line="Instant",
        attributes={"color_identity": ["U"]},
    )
    db_session.add_all([creature, instant])
    await db_session.flush()

    db_session.add_all([
        LibraryItem(library_id=sample_library.id, catalog_item_id=creature.id, quantity=2, condition=1),
        LibraryItem(library_id=sample_library.id, catalog_item_id=instant.id, quantity=1, condition=1),
    ])
    await db_session.commit()

    repo = LibraryRepository(db_session)
    stats = await repo.get_stats(sample_library.id)

    cb = stats["color_breakdown"]
    assert cb.get("W", 0) >= 1
    assert cb.get("U", 0) >= 1

    tb = stats["type_breakdown"]
    assert tb.get("Creature", 0) >= 1
    assert tb.get("Instant", 0) >= 1

    sb = stats["set_breakdown"]
    assert sb.get("Test Set", 0) >= 1


@pytest.mark.asyncio
async def test_collection_timeline(db_session: AsyncSession, sample_library: UserLibrary) -> None:
    """collection_timeline devuelve entradas mensuales ordenadas con month y cards_added."""
    import datetime

    repo = LibraryRepository(db_session)

    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=3,
    )
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=2,
    )
    await db_session.commit()

    stats = await repo.get_stats(sample_library.id)

    assert "collection_timeline" in stats
    timeline = stats["collection_timeline"]
    assert isinstance(timeline, list)
    assert len(timeline) >= 1

    entry = timeline[0]
    assert "month" in entry
    assert "cards_added" in entry
    assert isinstance(entry["cards_added"], int)
    assert entry["cards_added"] >= 5
    # Formato YYYY-MM
    datetime.datetime.strptime(entry["month"], "%Y-%m")
