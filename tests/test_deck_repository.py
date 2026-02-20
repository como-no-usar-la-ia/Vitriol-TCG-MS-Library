"""Unit tests for Deck repository methods."""

import uuid

import pytest
from sqlalchemy import text

from library_service.db.repository import LibraryRepository


class TestDeckRepository:
    """Tests for Deck repository methods."""

    @pytest.fixture
    async def setup_library(self, db_session, ensure_test_tenant):
        """Create a library for testing."""
        repo = LibraryRepository(db_session)
        library = await repo.get_or_create_library(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
        )
        await db_session.commit()
        return library

    @pytest.fixture
    async def game_id(self, db_session, test_game):
        """Get MTG game ID."""
        return test_game

    async def test_create_deck(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test creating a new deck."""
        repo = LibraryRepository(db_session)

        deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Test Deck",
            game_id=game_id,
            description="A test deck",
        )

        assert deck.id is not None
        assert deck.name == "Test Deck"
        assert deck.game_id == game_id
        assert deck.description == "A test deck"
        assert deck.card_count == 0
        assert deck.is_archived is False

    async def test_create_deck_with_location(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test creating a deck with a location."""
        repo = LibraryRepository(db_session)

        # Create a location first
        location = await repo.create_location(
            library_id=setup_library.id,
            name="Deck Box",
            location_type="box",
        )
        await db_session.commit()

        deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Located Deck",
            game_id=game_id,
            location_id=location.id,
        )

        assert deck.location_id == location.id

    async def test_get_deck(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test getting a deck by ID."""
        repo = LibraryRepository(db_session)

        created = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Get Test Deck",
            game_id=game_id,
        )
        await db_session.commit()

        fetched = await repo.get_deck(created.id)
        assert fetched is not None
        assert fetched.id == created.id
        assert fetched.name == "Get Test Deck"

    async def test_get_deck_not_found(self, db_session):
        """Test getting a non-existent deck."""
        repo = LibraryRepository(db_session)

        fetched = await repo.get_deck(uuid.uuid4())
        assert fetched is None

    async def test_get_decks_by_user(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test listing decks for a user."""
        repo = LibraryRepository(db_session)

        # Count existing decks
        existing_decks = await repo.get_decks_by_user(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
        )
        initial_count = len(existing_decks)

        # Create multiple decks
        for i in range(3):
            await repo.create_deck(
                tenant_id=ensure_test_tenant,
                user_id="test-user",
                name=f"Deck {i}",
                game_id=game_id,
            )
        await db_session.commit()

        decks = await repo.get_decks_by_user(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
        )

        assert len(decks) == initial_count + 3

    async def test_get_decks_by_user_with_game_filter(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test listing decks filtered by game."""
        repo = LibraryRepository(db_session)

        # Create a unique game ID for this test to ensure isolation
        unique_game_id = uuid.uuid4()
        await db_session.execute(text("""
            INSERT INTO game (id, code, name, is_active, created_at, updated_at)
            VALUES (:id, :code, :name, true, NOW(), NOW())
            ON CONFLICT (code) DO NOTHING
        """), {"id": str(unique_game_id), "code": f"filter-test-{unique_game_id.hex[:8]}", "name": "Filter Test Game"})

        # Create deck for unique game
        mtg_deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="MTG Deck",
            game_id=unique_game_id,
        )

        # Create another game and deck
        other_game_id = uuid.uuid4()
        await db_session.execute(text("""
            INSERT INTO game (id, code, name, is_active, created_at, updated_at)
            VALUES (:id, :code, :name, true, NOW(), NOW())
            ON CONFLICT (code) DO NOTHING
        """), {"id": str(other_game_id), "code": f"test-game-{other_game_id.hex[:8]}", "name": "Test Game"})

        await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Other Game Deck",
            game_id=other_game_id,
        )
        await db_session.commit()

        # Filter by unique game
        mtg_decks = await repo.get_decks_by_user(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            game_id=unique_game_id,
        )

        assert len(mtg_decks) == 1
        assert mtg_decks[0].name == "MTG Deck"

    async def test_get_decks_exclude_archived(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test that archived decks are excluded by default."""
        repo = LibraryRepository(db_session)

        # Use unique user to ensure isolation
        unique_user = f"archive-test-user-{uuid.uuid4().hex[:8]}"

        # Create active deck
        await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id=unique_user,
            name="Active Deck",
            game_id=game_id,
        )

        # Create and archive another deck
        archived = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id=unique_user,
            name="Archived Deck",
            game_id=game_id,
        )
        archived.is_archived = True
        await db_session.commit()

        # Default should exclude archived
        decks = await repo.get_decks_by_user(
            tenant_id=ensure_test_tenant,
            user_id=unique_user,
        )
        assert len(decks) == 1
        assert decks[0].name == "Active Deck"

        # With include_archived=True
        all_decks = await repo.get_decks_by_user(
            tenant_id=ensure_test_tenant,
            user_id=unique_user,
            include_archived=True,
        )
        assert len(all_decks) == 2

    async def test_update_deck(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test updating a deck."""
        repo = LibraryRepository(db_session)

        deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Original Name",
            game_id=game_id,
            description="Original description",
        )
        await db_session.commit()

        updated = await repo.update_deck(
            deck_id=deck.id,
            name="New Name",
            description="New description",
        )
        await db_session.commit()

        assert updated is not None
        assert updated.name == "New Name"
        assert updated.description == "New description"

    async def test_update_deck_not_found(self, db_session):
        """Test updating a non-existent deck."""
        repo = LibraryRepository(db_session)

        updated = await repo.update_deck(
            deck_id=uuid.uuid4(),
            name="New Name",
        )
        assert updated is None

    async def test_update_deck_archive(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test archiving/unarchiving a deck."""
        repo = LibraryRepository(db_session)

        deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Deck to Archive",
            game_id=game_id,
        )
        await db_session.commit()

        # Archive
        archived = await repo.update_deck(
            deck_id=deck.id,
            is_archived=True,
        )
        await db_session.commit()
        assert archived.is_archived is True

        # Unarchive
        unarchived = await repo.update_deck(
            deck_id=deck.id,
            is_archived=False,
        )
        await db_session.commit()
        assert unarchived.is_archived is False

    async def test_delete_deck(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test deleting a deck."""
        repo = LibraryRepository(db_session)

        deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Deck to Delete",
            game_id=game_id,
        )
        await db_session.commit()

        deck_id = deck.id
        deleted = await repo.delete_deck(deck_id)
        await db_session.commit()

        assert deleted is True

        # Verify it's gone
        fetched = await repo.get_deck(deck_id)
        assert fetched is None

    async def test_delete_deck_not_found(self, db_session):
        """Test deleting a non-existent deck."""
        repo = LibraryRepository(db_session)

        deleted = await repo.delete_deck(uuid.uuid4())
        assert deleted is False

    async def test_get_deck_stats(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test getting deck statistics."""
        repo = LibraryRepository(db_session)

        deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Stats Test Deck",
            game_id=game_id,
        )
        await db_session.commit()

        stats = await repo.get_deck_stats(deck.id)

        assert stats is not None
        assert stats["deck_id"] == str(deck.id)
        assert stats["name"] == "Stats Test Deck"
        assert stats["card_count"] == 0
        assert stats["actual_card_count"] == 0
        assert stats["item_count"] == 0

    async def test_get_deck_stats_not_found(self, db_session):
        """Test getting stats for non-existent deck."""
        repo = LibraryRepository(db_session)

        stats = await repo.get_deck_stats(uuid.uuid4())
        assert stats is None

    async def test_get_deck_items_empty(self, db_session, ensure_test_tenant, setup_library, game_id):
        """Test getting items from an empty deck."""
        repo = LibraryRepository(db_session)

        deck = await repo.create_deck(
            tenant_id=ensure_test_tenant,
            user_id="test-user",
            name="Empty Deck",
            game_id=game_id,
        )
        await db_session.commit()

        items, total = await repo.get_deck_items(deck.id)

        assert items == []
        assert total == 0
