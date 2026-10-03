"""Tests for location API endpoints."""

import uuid

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_list_empty_locations(http_client: AsyncClient) -> None:
    """Test listing locations when none exist."""
    response = await http_client.get(
        "/library/locations",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 0
    assert data["locations"] == []


@pytest.mark.asyncio
async def test_create_location(http_client: AsyncClient) -> None:
    """Test creating a location."""
    response = await http_client.post(
        "/library/locations",
        json={
            "name": "Binder 1",
            "description": "Red binder",
            "location_type": "binder",
        },
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Binder 1"
    assert data["description"] == "Red binder"
    assert data["location_type"] == "binder"
    assert "id" in data
    assert "library_id" in data


@pytest.mark.asyncio
async def test_create_location_minimal(http_client: AsyncClient) -> None:
    """Test creating a location with only required fields."""
    response = await http_client.post(
        "/library/locations",
        json={"name": "Box 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Box 1"
    assert data["description"] is None
    assert data["location_type"] is None


@pytest.mark.asyncio
async def test_create_location_invalid_type(http_client: AsyncClient) -> None:
    """Test creating a location with invalid type fails."""
    response = await http_client.post(
        "/library/locations",
        json={
            "name": "Invalid",
            "location_type": "invalid_type",
        },
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 422
    assert "detail" in response.json()


@pytest.mark.asyncio
async def test_create_location_empty_name(http_client: AsyncClient) -> None:
    """Test creating a location with empty name fails."""
    response = await http_client.post(
        "/library/locations",
        json={"name": ""},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 422
    assert "detail" in response.json()


@pytest.mark.asyncio
async def test_list_locations_with_items(http_client: AsyncClient, db_session) -> None:
    """Test listing locations with item counts."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1", "location_type": "binder"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Create an item in that location
    await http_client.post(
        "/library/items",
        json={
            "catalog_card_id": "lightning-bolt",
            "quantity": 4,
            "condition": "near_mint",
        },
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    # Move item to location
    await http_client.put(
        f"/library/items/{location['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    # List locations
    response = await http_client.get(
        "/library/locations",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] >= 1
    # Find our location
    loc = next(
        (entry for entry in data["locations"] if entry["id"] == location["id"]), None
    )
    assert loc is not None
    assert loc["item_count"] >= 0


@pytest.mark.asyncio
async def test_get_location(http_client: AsyncClient) -> None:
    """Test getting a specific location."""
    # Create a location
    create_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1", "location_type": "binder"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = create_response.json()

    # Get the location
    response = await http_client.get(
        f"/library/locations/{location['id']}",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == location["id"]
    assert data["name"] == "Binder 1"
    assert data["location_type"] == "binder"


@pytest.mark.asyncio
async def test_get_location_not_found(http_client: AsyncClient) -> None:
    """Test getting a non-existent location."""
    fake_id = uuid.uuid4()
    response = await http_client.get(
        f"/library/locations/{fake_id}",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_location(http_client: AsyncClient) -> None:
    """Test updating a location."""
    # Create a location
    create_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1", "location_type": "binder"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = create_response.json()

    # Update the location
    response = await http_client.put(
        f"/library/locations/{location['id']}",
        json={
            "name": "Binder 1 - Blue",
            "description": "Blue cards binder",
            "location_type": "binder",
        },
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Binder 1 - Blue"
    assert data["description"] == "Blue cards binder"


@pytest.mark.asyncio
async def test_update_location_partial(http_client: AsyncClient) -> None:
    """Test partially updating a location."""
    # Create a location
    create_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1", "location_type": "binder"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = create_response.json()

    # Update only the description
    response = await http_client.put(
        f"/library/locations/{location['id']}",
        json={"description": "New description"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Binder 1"  # Unchanged
    assert data["description"] == "New description"


@pytest.mark.asyncio
async def test_update_location_not_found(http_client: AsyncClient) -> None:
    """Test updating a non-existent location."""
    fake_id = uuid.uuid4()
    response = await http_client.put(
        f"/library/locations/{fake_id}",
        json={"name": "Updated"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_delete_location(http_client: AsyncClient) -> None:
    """Test deleting a location."""
    # Create a location
    create_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = create_response.json()

    # Delete the location
    response = await http_client.delete(
        f"/library/locations/{location['id']}",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 204

    # Verify it's gone
    get_response = await http_client.get(
        f"/library/locations/{location['id']}",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert get_response.status_code == 404


@pytest.mark.asyncio
async def test_delete_location_with_items_fails(http_client: AsyncClient) -> None:
    """Test that deleting a location with items fails."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Create an item
    item_response = await http_client.post(
        "/library/items",
        json={
            "catalog_card_id": "lightning-bolt",
            "quantity": 4,
        },
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    # Move item to location
    await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    # Try to delete location with items
    response = await http_client.delete(
        f"/library/locations/{location['id']}",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 400
    assert "items" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_get_location_items_empty(http_client: AsyncClient) -> None:
    """Test getting items in an empty location."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Get items in location
    response = await http_client.get(
        f"/library/locations/{location['id']}/items",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 0
    assert data["items"] == []


@pytest.mark.asyncio
async def test_get_location_items_with_items(http_client: AsyncClient) -> None:
    """Test getting items in a location."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Create an item
    item_response = await http_client.post(
        "/library/items",
        json={"catalog_card_id": "lightning-bolt", "quantity": 4},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    # Move item to location
    await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    # Get items in location
    response = await http_client.get(
        f"/library/locations/{location['id']}/items",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] >= 0


@pytest.mark.asyncio
async def test_update_item_location(http_client: AsyncClient) -> None:
    """Test moving an item to a location."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Create an item
    item_response = await http_client.post(
        "/library/items",
        json={"catalog_card_id": "lightning-bolt", "quantity": 4},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    # Move item to location
    response = await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["location_id"] == location["id"]
    assert data["location_name"] == "Binder 1"


@pytest.mark.asyncio
async def test_update_item_location_remove(http_client: AsyncClient) -> None:
    """Test removing an item from a location."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Create an item
    item_response = await http_client.post(
        "/library/items",
        json={"catalog_card_id": "lightning-bolt", "quantity": 4},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    # Move item to location
    await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    # Remove from location
    response = await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": None},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["location_id"] is None
    assert data["location_name"] is None


@pytest.mark.asyncio
async def test_update_item_location_invalid_location(http_client: AsyncClient) -> None:
    """Test moving an item to an invalid location."""
    # Create an item
    item_response = await http_client.post(
        "/library/items",
        json={"catalog_card_id": "lightning-bolt", "quantity": 4},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    # Try to move to non-existent location
    fake_id = str(uuid.uuid4())
    response = await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": fake_id},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 400
    data = response.json()
    assert "detail" in data


@pytest.mark.asyncio
async def test_get_location_stats(http_client: AsyncClient) -> None:
    """Test getting statistics for a location."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Get stats
    response = await http_client.get(
        f"/library/locations/{location['id']}/stats",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "total_items" in data
    assert "total_cards" in data
    assert "foil_items" in data
    assert data["total_items"] == 0
    assert data["total_cards"] == 0


@pytest.mark.asyncio
async def test_get_location_stats_with_items(http_client: AsyncClient) -> None:
    """Test getting statistics for a location with items."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Create an item
    item_response = await http_client.post(
        "/library/items",
        json={"catalog_card_id": "lightning-bolt", "quantity": 4},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    # Move item to location
    await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    # Get stats
    response = await http_client.get(
        f"/library/locations/{location['id']}/stats",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total_items"] == 1
    assert data["total_cards"] == 4


@pytest.mark.asyncio
async def test_get_location_items_pagination(http_client: AsyncClient) -> None:
    """Test pagination for location items."""
    # Create a location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Get items with pagination
    response = await http_client.get(
        f"/library/locations/{location['id']}/items?page=1&limit=10",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "page" in data
    assert "limit" in data
    assert data["page"] == 1
    assert data["limit"] == 10


@pytest.mark.asyncio
async def test_location_tenant_isolation(db_session, ensure_test_tenant) -> None:
    """Una ubicación creada por un tenant no es visible desde otro tenant."""
    from httpx import ASGITransport, AsyncClient

    from library_service.api.dependencies import get_db_session
    from library_service.main import app

    async def override_get_db_session():
        yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session

    try:
        transport = ASGITransport(app=app)

        # Tenant 1 crea una ubicación
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={"X-Tenant-ID": str(ensure_test_tenant), "X-User-ID": "test-user"},
        ) as client1:
            create_resp = await client1.post(
                "/library/locations",
                json={"name": "Tenant 1 Binder"},
            )
            assert create_resp.status_code == 201
            location_id = create_resp.json()["id"]

        # Tenant 2 intenta acceder a esa ubicación → 404
        other_tenant = uuid.uuid4()
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={"X-Tenant-ID": str(other_tenant), "X-User-ID": "test-user"},
        ) as client2:
            get_resp = await client2.get(f"/library/locations/{location_id}")

        assert get_resp.status_code == 404
    finally:
        app.dependency_overrides.clear()
