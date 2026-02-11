"""Tests for advanced filters (set_code, colors, price) that require catalog service."""

import uuid

import pytest
from httpx import AsyncClient

# Import the decorator from the conftest module
from .conftest import catalog_required


@catalog_required
@pytest.mark.asyncio
async def test_filter_by_set_code(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test filtering by set code."""
    from library_service.db.models import UserLibrary, LibraryItem
    from catalog_service.db.models import CatalogItem

    # Create library using tenant from ensure_test_tenant fixture
    tenant_id = ensure_test_tenant
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Use existing game from seed data
    from sqlalchemy import text
    result = await db_session.execute(text("SELECT id FROM game WHERE code = 'mtg'"))
    game_id = result.scalar_one()

    # Create catalog items with different sets
    item_dmu = CatalogItem(
        game_id=game_id,
        canonical_name="Card A",
        set_code="dmu",
        collector_number="1",
        rarity="rare",
        attributes={"color_identity": ["U"], "prices": {"usd": "1.00"}},
    )
    item_neo = CatalogItem(
        game_id=game_id,
        canonical_name="Card B",
        set_code="neo",
        collector_number="1",
        rarity="rare",
        attributes={"color_identity": ["B"], "prices": {"usd": "2.00"}},
    )
    db_session.add_all([item_dmu, item_neo])
    await db_session.flush()

    # Create library items without obsolete fields
    lib_item_1 = LibraryItem(
        library_id=library.id,
        catalog_item_id=item_dmu.id,
        quantity=1,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    lib_item_2 = LibraryItem(
        library_id=library.id,
        catalog_item_id=item_neo.id,
        quantity=1,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    db_session.add_all([lib_item_1, lib_item_2])
    await db_session.commit()

    # Filter by set_code
    response = await http_client.get(
        "/library?set_code=dmu",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert len(data["items"]) == 1
    assert data["items"][0]["quantity"] == 1


@catalog_required
@pytest.mark.asyncio
async def test_filter_by_colors(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test filtering by color identity."""
    from library_service.db.models import UserLibrary, LibraryItem
    from catalog_service.db.models import CatalogItem

    # Create library using tenant from ensure_test_tenant fixture
    tenant_id = ensure_test_tenant
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Use existing game from seed data
    from sqlalchemy import text
    result = await db_session.execute(text("SELECT id FROM game WHERE code = 'mtg'"))
    game_id = result.scalar_one()

    # Create catalog items with different colors
    item_u = CatalogItem(
        game_id=game_id,
        canonical_name="Blue Card",
        set_code="dmu",
        collector_number="1",
        rarity="rare",
        attributes={"color_identity": ["U"], "prices": {"usd": "1.00"}},
    )
    item_ub = CatalogItem(
        game_id=game_id,
        canonical_name="UB Card",
        set_code="dmu",
        collector_number="2",
        rarity="rare",
        attributes={"color_identity": ["U", "B"], "prices": {"usd": "2.00"}},
    )
    item_r = CatalogItem(
        game_id=game_id,
        canonical_name="Red Card",
        set_code="dmu",
        collector_number="3",
        rarity="rare",
        attributes={"color_identity": ["R"], "prices": {"usd": "0.50"}},
    )
    db_session.add_all([item_u, item_ub, item_r])
    await db_session.flush()

    # Create library items without obsolete fields
    lib_items = [
        LibraryItem(
            library_id=library.id,
            catalog_item_id=item.id,
            quantity=1,
            condition=1,  # CardCondition.NEAR_MINT.value
        )
        for item in [item_u, item_ub, item_r]
    ]
    db_session.add_all(lib_items)
    await db_session.commit()

    # Filter by U (should match Blue Card and UB Card)
    response = await http_client.get(
        "/library?colors=U",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2

    # Filter by U,B (should match only UB Card)
    response = await http_client.get(
        "/library?colors=U,B",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1


@catalog_required
@pytest.mark.asyncio
async def test_filter_by_price_range(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test filtering by price range."""
    from library_service.db.models import UserLibrary, LibraryItem
    from catalog_service.db.models import CatalogItem

    # Create library using tenant from ensure_test_tenant fixture
    tenant_id = ensure_test_tenant
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Use existing game from seed data
    from sqlalchemy import text
    result = await db_session.execute(text("SELECT id FROM game WHERE code = 'mtg'"))
    game_id = result.scalar_one()

    # Create catalog items with different prices
    item_1 = CatalogItem(
        game_id=game_id,
        canonical_name="Cheap Card",
        set_code="dmu",
        collector_number="1",
        rarity="common",
        attributes={"color_identity": ["U"], "prices": {"usd": "0.50"}},
    )
    item_2 = CatalogItem(
        game_id=game_id,
        canonical_name="Medium Card",
        set_code="dmu",
        collector_number="2",
        rarity="rare",
        attributes={"color_identity": ["B"], "prices": {"usd": "2.50"}},
    )
    item_3 = CatalogItem(
        game_id=game_id,
        canonical_name="Expensive Card",
        set_code="dmu",
        collector_number="3",
        rarity="mythic",
        attributes={"color_identity": ["R"], "prices": {"usd": "10.00"}},
    )
    db_session.add_all([item_1, item_2, item_3])
    await db_session.flush()

    # Create library items without obsolete fields
    lib_items = [
        LibraryItem(
            library_id=library.id,
            catalog_item_id=item.id,
            quantity=1,
            condition=1,  # CardCondition.NEAR_MINT.value
        )
        for item in [item_1, item_2, item_3]
    ]
    db_session.add_all(lib_items)
    await db_session.commit()

    # Filter by min_price=1.00 (should match Medium and Expensive)
    response = await http_client.get(
        "/library?min_price=1.00",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2

    # Filter by max_price=5.00 (should match Cheap and Medium)
    response = await http_client.get(
        "/library?max_price=5.00",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2

    # Filter by price range 1.00-5.00 (should match only Medium)
    response = await http_client.get(
        "/library?min_price=1.00&max_price=5.00",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1


@pytest.mark.asyncio
async def test_filter_invalid_color(http_client: AsyncClient, ensure_test_tenant) -> None:
    """Test filtering with invalid color returns 400."""
    response = await http_client.get(
        "/library?colors=X",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 400
    assert "Invalid color" in response.json()["detail"]


@catalog_required
@pytest.mark.asyncio
async def test_combined_filters(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test combining multiple filters."""
    from library_service.db.models import UserLibrary, LibraryItem
    from catalog_service.db.models import CatalogItem

    # Create library using tenant from ensure_test_tenant fixture
    tenant_id = ensure_test_tenant
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Use existing game from seed data
    from sqlalchemy import text
    result = await db_session.execute(text("SELECT id FROM game WHERE code = 'mtg'"))
    game_id = result.scalar_one()

    # Create catalog items
    item_dmu_u = CatalogItem(
        game_id=game_id,
        canonical_name="DMU Blue",
        set_code="dmu",
        collector_number="1",
        rarity="rare",
        attributes={"color_identity": ["U"], "prices": {"usd": "1.00"}},
    )
    item_dmu_r = CatalogItem(
        game_id=game_id,
        canonical_name="DMU Red",
        set_code="dmu",
        collector_number="2",
        rarity="rare",
        attributes={"color_identity": ["R"], "prices": {"usd": "3.00"}},
    )
    item_neo_u = CatalogItem(
        game_id=game_id,
        canonical_name="NEO Blue",
        set_code="neo",
        collector_number="1",
        rarity="rare",
        attributes={"color_identity": ["U"], "prices": {"usd": "2.00"}},
    )
    db_session.add_all([item_dmu_u, item_dmu_r, item_neo_u])
    await db_session.flush()

    # Create library items without obsolete fields
    lib_items = [
        LibraryItem(
            library_id=library.id,
            catalog_item_id=item.id,
            quantity=1,
            condition=1,  # CardCondition.NEAR_MINT.value
        )
        for item in [item_dmu_u, item_dmu_r, item_neo_u]
    ]
    db_session.add_all(lib_items)
    await db_session.commit()

    # Filter by set_code=dmu AND colors=U
    response = await http_client.get(
        "/library?set_code=dmu&colors=U",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1

    # Add min_price filter
    response = await http_client.get(
        "/library?set_code=dmu&min_price=2.00",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
