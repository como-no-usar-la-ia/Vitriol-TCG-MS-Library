"""Tests for HTTP API endpoints."""

import uuid

import pytest
from httpx import AsyncClient

# Fixed test tenant UUID (matches ensure_test_tenant fixture)
TEST_TENANT_ID = str(uuid.UUID("00000000-0000-0000-0000-000000000001"))


@pytest.mark.asyncio
async def test_list_empty_library(http_client: AsyncClient) -> None:
    """Test listing an empty library."""
    response = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert data["page"] == 1


@pytest.mark.asyncio
async def test_list_library_with_items(http_client: AsyncClient, db_session) -> None:
    """Test listing library with items."""
    from library_service.db.models import UserLibrary, LibraryItem
    from sqlalchemy import text

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition_enum="near_mint",
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["quantity"] == 4


@pytest.mark.asyncio
async def test_create_item(http_client: AsyncClient) -> None:
    """Test creating a new library item via API."""
    response = await http_client.post(
        "/library/items",
        json={
            "catalog_card_id": "scryfall-123",
            "quantity": 4,
            "condition": "near_mint",
            "language": "en",
            "is_foil": False,
        },
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["catalog_item_id"] is not None
    assert data["quantity"] == 4
    assert data["condition"] == "near_mint" or data["condition_enum"] == "near_mint"
    assert data["is_foil"] is False


@pytest.mark.asyncio
async def test_create_item_invalid_quantity(http_client: AsyncClient) -> None:
    """Test creating item with invalid quantity."""
    response = await http_client.post(
        "/library/items",
        json={
            "catalog_card_id": "scryfall-123",
            "quantity": -1,  # Invalid
        },
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_get_item(http_client: AsyncClient, db_session) -> None:
    """Test getting a specific item."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition_enum="near_mint",
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.get(
        f"/library/items/{item.id}",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(item.id)
    assert data["quantity"] == 4


@pytest.mark.asyncio
async def test_get_item_not_found(http_client: AsyncClient) -> None:
    """Test getting a non-existent item."""
    fake_id = uuid.uuid4()

    response = await http_client.get(
        f"/library/items/{fake_id}",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_item(http_client: AsyncClient, db_session) -> None:
    """Test updating an item."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition_enum="near_mint",
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.patch(
        f"/library/items/{item.id}",
        json={
            "quantity": 10,
        },
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["quantity"] == 10


@pytest.mark.asyncio
async def test_delete_item(http_client: AsyncClient, db_session) -> None:
    """Test deleting an item."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition_enum="near_mint",
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.delete(
        f"/library/items/{item.id}",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 204

    # Verify it's deleted
    get_response = await http_client.get(
        f"/library/items/{item.id}",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )
    assert get_response.status_code == 404


@pytest.mark.asyncio
async def test_get_library_stats(http_client: AsyncClient, db_session) -> None:
    """Test getting library statistics."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create items without obsolete fields
    item1 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=5,
        condition_enum="near_mint",
    )
    item2 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=3,
        condition_enum="near_mint",
        is_foil=True,
    )
    db_session.add_all([item1, item2])
    await db_session.commit()

    response = await http_client.get(
        "/library/stats",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total_items"] == 2
    assert data["total_cards"] == 8
    assert data["foil_items"] == 1


@pytest.mark.asyncio
async def test_search_items(http_client: AsyncClient, db_session) -> None:
    """Test searching items by name."""
    from library_service.db.models import UserLibrary, LibraryItem
    from catalog_service.db.models import CatalogItem, Game
    from sqlalchemy import text

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create catalog items for search
    # First create a game
    game = Game(code="mtg", name="Magic: The Gathering")
    db_session.add(game)
    await db_session.flush()

    # Create catalog items
    catalog1 = CatalogItem(
        game_id=game.id,
        canonical_name="Lightning Bolt",
        set_code="A25",
        collector_number="141",
    )
    catalog2 = CatalogItem(
        game_id=game.id,
        canonical_name="Counterspell",
        set_code="A25",
        collector_number="56",
    )
    db_session.add_all([catalog1, catalog2])
    await db_session.flush()

    # Create library items without obsolete fields
    item1 = LibraryItem(
        library_id=library.id,
        catalog_item_id=catalog1.id,
        quantity=4,
        condition_enum="near_mint",
    )
    item2 = LibraryItem(
        library_id=library.id,
        catalog_item_id=catalog2.id,
        quantity=2,
        condition_enum="near_mint",
    )
    db_session.add_all([item1, item2])
    await db_session.commit()

    response = await http_client.get(
        "/library?search=Bolt",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["quantity"] == 4


@pytest.mark.asyncio
async def test_filter_by_foil(http_client: AsyncClient, db_session) -> None:
    """Test filtering items by foil status."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create items without obsolete fields
    item1 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition_enum="near_mint",
        is_foil=False,
    )
    item2 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=2,
        condition_enum="near_mint",
        is_foil=True,
    )
    db_session.add_all([item1, item2])
    await db_session.commit()

    response = await http_client.get(
        "/library?is_foil=true",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["is_foil"] is True


@pytest.mark.asyncio
async def test_health_check(http_client: AsyncClient) -> None:
    """Test health check endpoint."""
    response = await http_client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "library-service"


@pytest.mark.asyncio
async def test_pagination(http_client: AsyncClient, db_session) -> None:
    """Test pagination of library items."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library with UUID tenant_id
    tenant_id = uuid.UUID(TEST_TENANT_ID)
    library = UserLibrary(
        tenant_id=tenant_id,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create many items without obsolete fields
    items = []
    for i in range(15):
        item = LibraryItem(
            library_id=library.id,
            catalog_item_id=uuid.uuid4(),
            quantity=1,
            condition_enum="near_mint",
        )
        items.append(item)
    db_session.add_all(items)
    await db_session.commit()

    # First page
    response = await http_client.get(
        "/library?page=1&limit=10",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 15
    assert data["page"] == 1
    assert data["limit"] == 10
    assert len(data["items"]) == 10

    # Second page
    response = await http_client.get(
        "/library?page=2&limit=10",
        headers={
            "X-Tenant-ID": TEST_TENANT_ID,
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 15
    assert data["page"] == 2
    assert len(data["items"]) == 5
