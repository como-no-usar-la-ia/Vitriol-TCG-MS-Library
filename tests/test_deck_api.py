"""API tests for Deck routes."""

import uuid

import pytest
from httpx import AsyncClient

from library_service.db.repository import LibraryRepository


class TestDeckAPI:
    """Tests for Deck API endpoints."""

    @pytest.fixture
    async def game_id(self, test_game):
        """Get MTG game ID."""
        return test_game

    async def test_create_deck(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test creating a deck via API."""
        response = await http_client.post(
            "/decks",
            json={
                "name": "API Test Deck",
                "game_id": str(game_id),
                "description": "Created via API",
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "API Test Deck"
        assert data["description"] == "Created via API"
        assert data["card_count"] == 0
        assert data["is_archived"] is False

    async def test_create_deck_with_location(
        self,
        http_client: AsyncClient,
        db_session,
        ensure_test_tenant,
        game_id: uuid.UUID,
    ):
        """Test creating a deck with location via API."""
        # First create a location
        repo = LibraryRepository(db_session)
        library = await repo.get_or_create_library(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
        )
        await db_session.commit()

        location = await repo.create_location(
            library_id=library.id,
            name="Deck Storage Box",
            location_type="box",
        )
        await db_session.commit()

        # Create deck with location
        response = await http_client.post(
            "/decks",
            json={
                "name": "Located Deck",
                "game_id": str(game_id),
                "location_id": str(location.id),
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["location_id"] == str(location.id)

    async def test_create_deck_missing_name(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test creating a deck without name fails."""
        response = await http_client.post(
            "/decks",
            json={
                "game_id": str(game_id),
            },
        )

        assert response.status_code == 422  # Validation error

    async def test_list_decks(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test listing decks via API."""
        # Create a few decks
        for i in range(3):
            await http_client.post(
                "/decks",
                json={
                    "name": f"List Test Deck {i}",
                    "game_id": str(game_id),
                },
            )

        response = await http_client.get("/decks")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 3
        assert len(data["items"]) >= 3

    async def test_list_decks_with_game_filter(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test listing decks filtered by game."""
        response = await http_client.get(
            "/decks",
            params={"game_id": str(game_id)},
        )

        assert response.status_code == 200
        data = response.json()
        for deck in data["items"]:
            assert deck["game_id"] == str(game_id)

    async def test_get_deck(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test getting a specific deck via API."""
        # Create a deck
        create_response = await http_client.post(
            "/decks",
            json={
                "name": "Get Test Deck",
                "game_id": str(game_id),
            },
        )
        deck_id = create_response.json()["id"]

        # Get the deck
        response = await http_client.get(f"/decks/{deck_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == deck_id
        assert data["name"] == "Get Test Deck"

    async def test_get_deck_not_found(
        self,
        http_client: AsyncClient,
    ):
        """Test getting a non-existent deck."""
        response = await http_client.get(f"/decks/{uuid.uuid4()}")

        assert response.status_code == 404

    async def test_update_deck(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test updating a deck via API."""
        # Create a deck
        create_response = await http_client.post(
            "/decks",
            json={
                "name": "Update Test Deck",
                "game_id": str(game_id),
            },
        )
        deck_id = create_response.json()["id"]

        # Update the deck
        response = await http_client.patch(
            f"/decks/{deck_id}",
            json={
                "name": "Updated Deck Name",
                "description": "Now with description",
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Updated Deck Name"
        assert data["description"] == "Now with description"

    async def test_update_deck_archive(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test archiving a deck via API."""
        # Create a deck
        create_response = await http_client.post(
            "/decks",
            json={
                "name": "Archive Test Deck",
                "game_id": str(game_id),
            },
        )
        deck_id = create_response.json()["id"]

        # Archive the deck
        response = await http_client.patch(
            f"/decks/{deck_id}",
            json={"is_archived": True},
        )

        assert response.status_code == 200
        assert response.json()["is_archived"] is True

        # Verify it's not in default list
        list_response = await http_client.get("/decks")
        deck_ids = [d["id"] for d in list_response.json()["items"]]
        assert deck_id not in deck_ids

        # But appears with include_archived
        archived_response = await http_client.get(
            "/decks",
            params={"include_archived": True},
        )
        archived_ids = [d["id"] for d in archived_response.json()["items"]]
        assert deck_id in archived_ids

    async def test_delete_deck(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test deleting a deck via API."""
        # Create a deck
        create_response = await http_client.post(
            "/decks",
            json={
                "name": "Delete Test Deck",
                "game_id": str(game_id),
            },
        )
        deck_id = create_response.json()["id"]

        # Delete the deck
        response = await http_client.delete(f"/decks/{deck_id}")

        assert response.status_code == 204

        # Verify it's gone
        get_response = await http_client.get(f"/decks/{deck_id}")
        assert get_response.status_code == 404

    async def test_delete_deck_not_found(
        self,
        http_client: AsyncClient,
    ):
        """Test deleting a non-existent deck."""
        response = await http_client.delete(f"/decks/{uuid.uuid4()}")

        assert response.status_code == 404

    async def test_get_deck_stats(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test getting deck statistics via API."""
        # Create a deck
        create_response = await http_client.post(
            "/decks",
            json={
                "name": "Stats Test Deck",
                "game_id": str(game_id),
            },
        )
        deck_id = create_response.json()["id"]

        # Get stats
        response = await http_client.get(f"/decks/{deck_id}/stats")

        assert response.status_code == 200
        data = response.json()
        assert data["deck_id"] == deck_id
        assert data["name"] == "Stats Test Deck"
        assert data["card_count"] == 0
        assert data["item_count"] == 0

    async def test_get_deck_items(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Test getting deck items via API."""
        # Create a deck
        create_response = await http_client.post(
            "/decks",
            json={
                "name": "Items Test Deck",
                "game_id": str(game_id),
            },
        )
        deck_id = create_response.json()["id"]

        # Get items (should be empty)
        response = await http_client.get(f"/decks/{deck_id}/items")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["items"] == []

    async def test_tenant_isolation(
        self,
        db_session,
        ensure_test_tenant,
        test_game,
    ):
        """Test that decks are isolated between tenants."""
        from httpx import ASGITransport
        from library_service.main import app
        from library_service.api.dependencies import get_db_session

        game_id = test_game

        # Override DB session
        async def override_get_db_session():
            yield db_session

        app.dependency_overrides[get_db_session] = override_get_db_session

        try:
            # Create deck with tenant 1
            headers1 = {
                "X-Tenant-ID": str(ensure_test_tenant),
                "X-User-ID": "test-user",
            }
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport,
                base_url="http://test",
                headers=headers1,
            ) as client1:
                create_response = await client1.post(
                    "/decks",
                    json={
                        "name": "Tenant 1 Deck",
                        "game_id": str(game_id),
                    },
                )
                deck_id = create_response.json()["id"]

            # Try to access with different tenant
            other_tenant = uuid.uuid4()
            headers2 = {
                "X-Tenant-ID": str(other_tenant),
                "X-User-ID": "test-user",
            }
            async with AsyncClient(
                transport=transport,
                base_url="http://test",
                headers=headers2,
            ) as client2:
                get_response = await client2.get(f"/decks/{deck_id}")

            assert get_response.status_code == 404
        finally:
            app.dependency_overrides.clear()

    async def test_unauthorized_access(
        self,
        game_id: uuid.UUID,
    ):
        """Test that unauthorized requests are rejected."""
        from httpx import ASGITransport
        from library_service.main import app

        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/decks",
                json={
                    "name": "Unauthorized Deck",
                    "game_id": str(game_id),
                },
            )

            # Should fail due to missing auth headers (422 for missing required headers)
            assert response.status_code == 422
