"""API tests for Deck routes."""

import uuid

import pytest
import pytest_asyncio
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

    async def test_deck_response_includes_game_code(
        self,
        http_client: AsyncClient,
        game_id: uuid.UUID,
    ):
        """Deck responses deben incluir game_code para que el cliente no hardcodee 'mtg'."""
        # create
        create_resp = await http_client.post(
            "/decks",
            json={"name": "GameCode Test Deck", "game_id": str(game_id)},
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        assert created.get("game_code") == "mtg"

        deck_id = created["id"]

        # get single
        get_resp = await http_client.get(f"/decks/{deck_id}")
        assert get_resp.status_code == 200
        assert get_resp.json().get("game_code") == "mtg"

        # list
        list_resp = await http_client.get("/decks")
        assert list_resp.status_code == 200
        matching = [d for d in list_resp.json()["items"] if d["id"] == deck_id]
        assert matching and matching[0].get("game_code") == "mtg"

        # update
        update_resp = await http_client.patch(
            f"/decks/{deck_id}", json={"name": "GameCode Updated"}
        )
        assert update_resp.status_code == 200
        assert update_resp.json().get("game_code") == "mtg"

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


class TestDeckCardAPI:
    """Tests for DeckCard endpoints (POST/GET/PATCH/DELETE /decks/{id}/cards)."""

    @pytest_asyncio.fixture
    async def deck_id(self, http_client: AsyncClient, test_game: uuid.UUID) -> str:
        """Create a deck and return its ID."""
        resp = await http_client.post(
            "/decks",
            json={"name": "DeckCard Test Deck", "game_id": str(test_game)},
        )
        assert resp.status_code == 201
        return resp.json()["id"]

    @pytest_asyncio.fixture
    async def catalog_item_id(
        self, db_session, test_game: uuid.UUID
    ) -> uuid.UUID:
        """Inserta un CatalogItem mínimo en la DB para que el JOIN de get_deck_cards funcione."""
        from sqlalchemy import text

        item_id = uuid.uuid4()
        await db_session.execute(
            text("""
                INSERT INTO catalog_item
                    (id, game_id, canonical_name, set_code, collector_number,
                     attributes, is_reprint, is_digital, created_at, updated_at)
                VALUES
                    (:id, :game_id, :name, :set_code, :num,
                     '{}', false, false, NOW(), NOW())
                ON CONFLICT DO NOTHING
            """),
            {
                "id": str(item_id),
                "game_id": str(test_game),
                "name": "Lightning Bolt",
                "set_code": "A25",
                "num": "141",
            },
        )
        await db_session.commit()
        return item_id

    async def test_add_deck_card(
        self,
        http_client: AsyncClient,
        deck_id: str,
        catalog_item_id: uuid.UUID,
    ) -> None:
        """POST /decks/{id}/cards → 201 con campos correctos."""
        resp = await http_client.post(
            f"/decks/{deck_id}/cards",
            json={"catalog_item_id": str(catalog_item_id), "quantity": 2},
        )

        assert resp.status_code == 201
        data = resp.json()
        assert data["deck_id"] == deck_id
        assert data["catalog_item_id"] == str(catalog_item_id)
        assert data["quantity"] == 2
        assert data["is_sideboard"] is False

    async def test_add_deck_card_upsert_increments_quantity(
        self,
        http_client: AsyncClient,
        deck_id: str,
        catalog_item_id: uuid.UUID,
    ) -> None:
        """Agregar la misma carta dos veces incrementa quantity (upsert)."""
        payload = {"catalog_item_id": str(catalog_item_id), "quantity": 1}
        await http_client.post(f"/decks/{deck_id}/cards", json=payload)
        resp = await http_client.post(f"/decks/{deck_id}/cards", json=payload)

        assert resp.status_code == 201
        assert resp.json()["quantity"] == 2

    async def test_list_deck_cards(
        self,
        http_client: AsyncClient,
        deck_id: str,
        catalog_item_id: uuid.UUID,
    ) -> None:
        """GET /decks/{id}/cards retorna las cartas del mazo."""
        await http_client.post(
            f"/decks/{deck_id}/cards",
            json={"catalog_item_id": str(catalog_item_id), "quantity": 3},
        )

        resp = await http_client.get(f"/decks/{deck_id}/cards")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["total_quantity"] == 3
        assert data["items"][0]["catalog_item_id"] == str(catalog_item_id)

    async def test_list_deck_cards_sideboard_filter(
        self,
        http_client: AsyncClient,
        deck_id: str,
        catalog_item_id: uuid.UUID,
    ) -> None:
        """GET /decks/{id}/cards?is_sideboard filtra correctamente."""
        await http_client.post(
            f"/decks/{deck_id}/cards",
            json={"catalog_item_id": str(catalog_item_id), "quantity": 1, "is_sideboard": True},
        )

        resp_main = await http_client.get(f"/decks/{deck_id}/cards", params={"is_sideboard": False})
        resp_side = await http_client.get(f"/decks/{deck_id}/cards", params={"is_sideboard": True})

        assert resp_main.status_code == 200
        assert resp_side.status_code == 200
        assert resp_main.json()["total"] == 0
        assert resp_side.json()["total"] == 1

    async def test_update_deck_card(
        self,
        http_client: AsyncClient,
        deck_id: str,
        catalog_item_id: uuid.UUID,
    ) -> None:
        """PATCH /decks/{id}/cards/{card_id} actualiza quantity."""
        add_resp = await http_client.post(
            f"/decks/{deck_id}/cards",
            json={"catalog_item_id": str(catalog_item_id), "quantity": 1},
        )
        card_id = add_resp.json()["id"]

        resp = await http_client.patch(
            f"/decks/{deck_id}/cards/{card_id}",
            json={"quantity": 4},
        )

        assert resp.status_code == 200
        assert resp.json()["quantity"] == 4

    async def test_delete_deck_card(
        self,
        http_client: AsyncClient,
        deck_id: str,
        catalog_item_id: uuid.UUID,
    ) -> None:
        """DELETE /decks/{id}/cards/{card_id} → 204; carta desaparece del listado."""
        add_resp = await http_client.post(
            f"/decks/{deck_id}/cards",
            json={"catalog_item_id": str(catalog_item_id), "quantity": 1},
        )
        card_id = add_resp.json()["id"]

        del_resp = await http_client.delete(f"/decks/{deck_id}/cards/{card_id}")
        assert del_resp.status_code == 204

        list_resp = await http_client.get(f"/decks/{deck_id}/cards")
        assert list_resp.json()["total"] == 0

    async def test_add_deck_card_deck_not_found(
        self,
        http_client: AsyncClient,
        catalog_item_id: uuid.UUID,
    ) -> None:
        """POST a un deck inexistente → 404."""
        resp = await http_client.post(
            f"/decks/{uuid.uuid4()}/cards",
            json={"catalog_item_id": str(catalog_item_id), "quantity": 1},
        )
        assert resp.status_code == 404

    async def test_delete_deck_card_not_found(
        self,
        http_client: AsyncClient,
        deck_id: str,
    ) -> None:
        """DELETE de una carta inexistente → 404."""
        resp = await http_client.delete(f"/decks/{deck_id}/cards/{uuid.uuid4()}")
        assert resp.status_code == 404


class TestDeckVisibility:
    """Tests para el campo is_visible en Deck."""

    async def test_is_visible_defaults_false(
        self,
        http_client: AsyncClient,
        test_game: uuid.UUID,
    ) -> None:
        """Deck creado sin is_visible → False por defecto."""
        resp = await http_client.post(
            "/decks",
            json={"name": "Visibility Test Deck", "game_id": str(test_game)},
        )
        assert resp.status_code == 201
        assert resp.json()["is_visible"] is False

    async def test_update_deck_is_visible(
        self,
        http_client: AsyncClient,
        test_game: uuid.UUID,
    ) -> None:
        """PATCH /decks/{id} con is_visible=True → actualiza y persiste."""
        create_resp = await http_client.post(
            "/decks",
            json={"name": "Toggle Visible Deck", "game_id": str(test_game)},
        )
        assert create_resp.status_code == 201
        deck_id = create_resp.json()["id"]

        patch_resp = await http_client.patch(
            f"/decks/{deck_id}",
            json={"is_visible": True},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["is_visible"] is True

        get_resp = await http_client.get(f"/decks/{deck_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["is_visible"] is True

    async def test_is_visible_defaults_false(
        self,
        http_client: AsyncClient,
        test_game: uuid.UUID,
    ) -> None:
        """Deck creado sin is_visible → False por defecto."""
        resp = await http_client.post(
            "/decks",
            json={"name": "Visibility Test Deck", "game_id": str(test_game)},
        )
        assert resp.status_code == 201
        assert resp.json()["is_visible"] is False

    async def test_update_deck_is_visible(
        self,
        http_client: AsyncClient,
        test_game: uuid.UUID,
    ) -> None:
        """PATCH /decks/{id} con is_visible=True → actualiza y persiste."""
        create_resp = await http_client.post(
            "/decks",
            json={"name": "Toggle Visible Deck", "game_id": str(test_game)},
        )
        assert create_resp.status_code == 201
        deck_id = create_resp.json()["id"]

        patch_resp = await http_client.patch(
            f"/decks/{deck_id}",
            json={"is_visible": True},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["is_visible"] is True

        get_resp = await http_client.get(f"/decks/{deck_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["is_visible"] is True
