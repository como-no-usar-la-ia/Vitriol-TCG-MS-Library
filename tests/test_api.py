"""Tests for HTTP API endpoints."""

import uuid

import pytest
from httpx import AsyncClient



@pytest.mark.asyncio
async def test_list_empty_library(http_client: AsyncClient, ensure_test_tenant) -> None:
    """Test listing an empty library."""
    response = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert data["page"] == 1


@pytest.mark.asyncio
async def test_list_library_with_items(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test listing library with items."""
    from library_service.db.models import UserLibrary, LibraryItem
    from sqlalchemy import text

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["quantity"] == 4


@pytest.mark.asyncio
async def test_create_item(http_client: AsyncClient, ensure_test_tenant) -> None:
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
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["catalog_item_id"] is not None
    assert data["quantity"] == 4
    assert data["condition"] == "near_mint"
    assert data["is_foil"] is False


@pytest.mark.asyncio
async def test_create_item_invalid_quantity(http_client: AsyncClient, ensure_test_tenant) -> None:
    """Test creating item with invalid quantity."""
    response = await http_client.post(
        "/library/items",
        json={
            "catalog_card_id": "scryfall-123",
            "quantity": -1,  # Invalid
        },
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 422  # Validation error
    data = response.json()
    assert "detail" in data


@pytest.mark.asyncio
async def test_get_item(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test getting a specific item."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.get(
        f"/library/items/{item.id}",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(item.id)
    assert data["quantity"] == 4


@pytest.mark.asyncio
async def test_get_item_not_found(http_client: AsyncClient, ensure_test_tenant) -> None:
    """Test getting a non-existent item."""
    fake_id = uuid.uuid4()

    response = await http_client.get(
        f"/library/items/{fake_id}",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_item(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test updating an item."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.patch(
        f"/library/items/{item.id}",
        json={
            "quantity": 10,
        },
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["quantity"] == 10


@pytest.mark.asyncio
async def test_delete_item(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test deleting an item."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create item without obsolete fields
    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    db_session.add(item)
    await db_session.commit()

    response = await http_client.delete(
        f"/library/items/{item.id}",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 204

    # Verify it's deleted
    get_response = await http_client.get(
        f"/library/items/{item.id}",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )
    assert get_response.status_code == 404


@pytest.mark.asyncio
async def test_get_library_stats(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test getting library statistics."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create items without obsolete fields
    item1 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=5,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    item2 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=3,
        condition=1,  # CardCondition.NEAR_MINT.value
        is_foil=True,
    )
    db_session.add_all([item1, item2])
    await db_session.commit()

    response = await http_client.get(
        "/library/stats",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total_items"] == 2
    assert data["total_cards"] == 8
    assert data["foil_items"] == 1


@pytest.mark.asyncio
async def test_search_items(http_client: AsyncClient, db_session, ensure_test_tenant, test_game) -> None:
    """Test searching items by name."""
    from library_service.db.models import UserLibrary, LibraryItem
    from mtcg_common.db.catalog import CatalogItem
    from sqlalchemy import text

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create catalog items using existing game
    catalog1 = CatalogItem(
        game_id=test_game,
        canonical_name="Lightning Bolt",
        set_code="A25",
        collector_number="141",
    )
    catalog2 = CatalogItem(
        game_id=test_game,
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
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    item2 = LibraryItem(
        library_id=library.id,
        catalog_item_id=catalog2.id,
        quantity=2,
        condition=1,  # CardCondition.NEAR_MINT.value
    )
    db_session.add_all([item1, item2])
    await db_session.commit()

    response = await http_client.get(
        "/library?search=Bolt",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["quantity"] == 4


@pytest.mark.asyncio
async def test_search_items_by_translated_name(http_client: AsyncClient, db_session, ensure_test_tenant, test_game) -> None:
    """Test searching items by any printed_name_* (translated names in all languages)."""
    from library_service.db.models import UserLibrary, LibraryItem
    from mtcg_common.db.catalog import CatalogItem

    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user-translated",
    )
    db_session.add(library)
    await db_session.flush()

    catalog_multi = CatalogItem(
        game_id=test_game,
        canonical_name="Counterspell",
        set_code="TST",
        collector_number="001",
        printed_name_es="Contraconjuro",
        printed_name_fr="Contresort",
        printed_name_it="Contromagia",
        printed_name_pt="Contrafeitiço",
        printed_name_de="Gegenzauber",
    )
    catalog_other = CatalogItem(
        game_id=test_game,
        canonical_name="Island",
        set_code="TST",
        collector_number="002",
    )
    db_session.add_all([catalog_multi, catalog_other])
    await db_session.flush()

    item_multi = LibraryItem(library_id=library.id, catalog_item_id=catalog_multi.id, quantity=4, condition=1)
    item_other = LibraryItem(library_id=library.id, catalog_item_id=catalog_other.id, quantity=2, condition=1)
    db_session.add_all([item_multi, item_other])
    await db_session.commit()

    headers = {"X-Tenant-ID": str(ensure_test_tenant), "X-User-ID": "test-user-translated"}

    # Inglés (canonical)
    response = await http_client.get("/library?search=Counterspell", headers=headers)
    assert response.status_code == 200
    assert response.json()["total"] == 1

    # Español
    response = await http_client.get("/library?search=Contraconjuro", headers=headers)
    assert response.status_code == 200
    assert response.json()["total"] == 1

    # Francés
    response = await http_client.get("/library?search=Contresort", headers=headers)
    assert response.status_code == 200
    assert response.json()["total"] == 1

    # Italiano
    response = await http_client.get("/library?search=Contromagia", headers=headers)
    assert response.status_code == 200
    assert response.json()["total"] == 1

    # Portugués
    response = await http_client.get("/library?search=Contraf", headers=headers)
    assert response.status_code == 200
    assert response.json()["total"] == 1

    # Alemán
    response = await http_client.get("/library?search=Gegenzauber", headers=headers)
    assert response.status_code == 200
    assert response.json()["total"] == 1


@pytest.mark.asyncio
async def test_filter_by_foil(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test filtering items by foil status."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
        user_id="test-user",
    )
    db_session.add(library)
    await db_session.flush()

    # Create items without obsolete fields
    item1 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=4,
        condition=1,  # CardCondition.NEAR_MINT.value
        is_foil=False,
    )
    item2 = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=2,
        condition=1,  # CardCondition.NEAR_MINT.value
        is_foil=True,
    )
    db_session.add_all([item1, item2])
    await db_session.commit()

    response = await http_client.get(
        "/library?is_foil=true",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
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
async def test_pagination(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """Test pagination of library items."""
    from library_service.db.models import UserLibrary, LibraryItem

    # Create library using test tenant
    library = UserLibrary(
        tenant_id=ensure_test_tenant,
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
            condition=1,  # CardCondition.NEAR_MINT.value
        )
        items.append(item)
    db_session.add_all(items)
    await db_session.commit()

    # First page
    response = await http_client.get(
        "/library?page=1&limit=10",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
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
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 15
    assert data["page"] == 2


# ============================================================
# batch_add_items
# ============================================================


@pytest.mark.asyncio
async def test_batch_add_items_creates_items(http_client: AsyncClient) -> None:
    """batch_add_items crea múltiples items en una sola llamada."""
    card_id_1 = str(uuid.uuid4())
    card_id_2 = str(uuid.uuid4())

    response = await http_client.post(
        "/library/items/batch",
        json={
            "items": [
                {"catalog_card_id": card_id_1, "quantity": 4, "condition": "near_mint", "language": "en", "is_foil": False},
                {"catalog_card_id": card_id_2, "quantity": 2, "condition": "played", "language": "es", "is_foil": True},
            ]
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["created"] == 2
    assert data["skipped"] == 0
    assert data["errors"] == []


@pytest.mark.asyncio
async def test_batch_add_items_skips_duplicates(http_client: AsyncClient) -> None:
    """batch_add_items incrementa cantidad si el item ya existe (upsert)."""
    card_id = str(uuid.uuid4())
    item_payload = {"catalog_card_id": card_id, "quantity": 1, "condition": "near_mint", "language": "en", "is_foil": False}

    # Primera inserción
    r1 = await http_client.post("/library/items/batch", json={"items": [item_payload]})
    assert r1.json()["created"] == 1

    # Segunda inserción — mismo item → upsert increments qty, no crea nuevo
    r2 = await http_client.post("/library/items/batch", json={"items": [item_payload]})
    assert r2.json()["created"] == 0
    assert r2.json()["skipped"] == 1


@pytest.mark.asyncio
async def test_batch_add_items_respects_deck_id(
    http_client: AsyncClient, db_session, test_game
) -> None:
    """batch_add_items asigna deck_id al item creado."""
    from library_service.db.models import LibraryItem
    from sqlalchemy import select

    # Crear deck vía API (usa el mismo tenant/user del http_client)
    deck_resp = await http_client.post(
        "/decks",
        json={"name": "Batch Test Deck", "game_id": str(test_game)},
    )
    assert deck_resp.status_code == 201
    deck_id = deck_resp.json()["id"]

    card_id = str(uuid.uuid4())
    response = await http_client.post(
        "/library/items/batch",
        json={
            "items": [
                {
                    "catalog_card_id": card_id,
                    "quantity": 1,
                    "condition": "near_mint",
                    "language": "en",
                    "is_foil": False,
                    "deck_id": deck_id,
                }
            ]
        },
    )

    assert response.status_code == 200
    assert response.json()["created"] == 1

    # Verificar que el item quedó con deck_id asignado
    result = await db_session.execute(
        select(LibraryItem).where(LibraryItem.deck_id == uuid.UUID(deck_id))
    )
    item = result.scalar_one_or_none()
    assert item is not None
    assert str(item.deck_id) == deck_id


@pytest.mark.asyncio
async def test_batch_add_items_respects_is_sideboard(
    http_client: AsyncClient, db_session, test_game
) -> None:
    """batch_add_items asigna is_sideboard correctamente."""
    from library_service.db.models import LibraryItem
    from sqlalchemy import select

    deck_resp = await http_client.post(
        "/decks",
        json={"name": "Sideboard Deck", "game_id": str(test_game)},
    )
    assert deck_resp.status_code == 201
    deck_id = deck_resp.json()["id"]

    card_id = str(uuid.uuid4())
    response = await http_client.post(
        "/library/items/batch",
        json={
            "items": [
                {
                    "catalog_card_id": card_id,
                    "quantity": 1,
                    "condition": "near_mint",
                    "language": "en",
                    "is_foil": False,
                    "deck_id": deck_id,
                    "is_sideboard": True,
                }
            ]
        },
    )

    assert response.status_code == 200
    assert response.json()["created"] == 1

    result = await db_session.execute(
        select(LibraryItem).where(LibraryItem.deck_id == uuid.UUID(deck_id))
    )
    item = result.scalar_one_or_none()
    assert item is not None
    assert item.is_sideboard is True


@pytest.mark.asyncio
async def test_batch_add_items_empty_returns_zero(http_client: AsyncClient) -> None:
    """batch_add_items con lista vacía retorna 0 sin error."""
    response = await http_client.post("/library/items/batch", json={"items": []})
    assert response.status_code == 200
    data = response.json()
    assert data["created"] == 0
    assert data["skipped"] == 0
    assert data["errors"] == []


@pytest.mark.asyncio
async def test_library_items_tenant_isolation(
    db_session,
    ensure_test_tenant,
) -> None:
    """Items de un tenant no son visibles desde otro tenant."""
    from httpx import ASGITransport
    from library_service.main import app
    from library_service.api.dependencies import get_db_session

    async def override_get_db_session():
        yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session

    try:
        transport = ASGITransport(app=app)

        # Tenant 1 agrega un ítem
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={"X-Tenant-ID": str(ensure_test_tenant), "X-User-ID": "test-user"},
        ) as client1:
            add_resp = await client1.post(
                "/library/items",
                json={"catalog_card_id": str(uuid.uuid4()), "quantity": 1},
            )
            assert add_resp.status_code == 201

        # Tenant 2 (diferente UUID) no debe ver esos ítems
        other_tenant = uuid.uuid4()
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={"X-Tenant-ID": str(other_tenant), "X-User-ID": "test-user"},
        ) as client2:
            list_resp = await client2.get("/library")

        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 0
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_item_is_for_sale(http_client: AsyncClient, db_session, ensure_test_tenant) -> None:
    """PATCH /library/items/{id} con is_for_sale=True → actualiza y aparece en respuesta."""
    from library_service.db.models import LibraryItem, UserLibrary

    library = UserLibrary(tenant_id=ensure_test_tenant, user_id="test-user")
    db_session.add(library)
    await db_session.flush()

    item = LibraryItem(
        library_id=library.id,
        catalog_item_id=uuid.uuid4(),
        quantity=1,
        condition=1,
    )
    db_session.add(item)
    await db_session.commit()

    assert item.is_for_sale is False

    response = await http_client.patch(
        f"/library/items/{item.id}",
        json={"is_for_sale": True},
        headers={"X-Tenant-ID": str(ensure_test_tenant), "X-User-ID": "test-user"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_for_sale"] is True
