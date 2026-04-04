"""Unit tests for deckbuilder module.

Tests for validator, analyzer, suggester, and format_rules.
Uses mocks to avoid database dependencies.
"""

import uuid
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from mtcg_common.db.catalog import CatalogItem
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import Deck
from library_service.deckbuilder import (
    DeckAnalyzer,
    DeckSuggester,
    DeckValidator,
    DeckAnalysis,
    DeckSuggestions,
    SuggestedCard,
    SuggestionCategory,
    ValidationResult,
    ValidationIssue,
    FormatRules,
    DeckFormat,
    FORMAT_RULES,
    get_format_rules,
    is_basic_land,
    BASIC_LANDS,
)


# ================================================================================
# Fixtures
# ================================================================================


@pytest.fixture
def mock_session() -> AsyncMock:
    """Create a mock async session."""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def sample_deck() -> MagicMock:
    """Create a sample deck mock."""
    deck = MagicMock(spec=Deck)
    deck.id = uuid.uuid4()
    deck.name = "Test Deck"
    deck.format_id = None
    deck.commander_id = None
    deck.estimated_price = None
    return deck


@pytest.fixture
def sample_catalog_item() -> MagicMock:
    """Create a sample catalog item mock."""
    item = MagicMock(spec=CatalogItem)
    item.id = uuid.uuid4()
    item.canonical_name = "Lightning Bolt"
    item.type_line = "Instant"
    item.mana_cost = "{R}"
    item.cmc = 1.0
    item.image_uri = "https://example.com/bolt.jpg"
    item.get_colors = MagicMock(return_value=["R"])
    return item


@pytest.fixture
def sample_library_item(sample_catalog_item: MagicMock) -> MagicMock:
    """Create a sample library item mock."""
    item = MagicMock()
    item.id = uuid.uuid4()
    item.catalog_item_id = sample_catalog_item.id
    item.quantity = 4
    return item


def make_catalog_item(
    name: str,
    type_line: str = "Instant",
    cmc: float = 1.0,
    colors: list[str] | None = None,
    color_identity: list[str] | None = None,
    mana_cost: str = "{R}",
    oracle_text: str = "",
) -> MagicMock:
    """Factory to create catalog item mocks."""
    item = MagicMock()
    item.id = uuid.uuid4()
    item.canonical_name = name
    item.type_line = type_line
    item.mana_cost = mana_cost
    item.cmc = cmc
    item.oracle_text = oracle_text
    item.image_uri = f"https://example.com/{name.lower().replace(' ', '-')}.jpg"
    item.game = "mtg"
    item.get_colors = MagicMock(return_value=colors or [])
    # Color identity defaults to same as colors if not specified
    item.get_color_identity = MagicMock(
        return_value=color_identity if color_identity is not None else (colors or [])
    )
    return item


def make_library_item(
    catalog_item: MagicMock,
    quantity: int = 1,
) -> MagicMock:
    """Factory to create library item mocks."""
    item = MagicMock()
    item.id = uuid.uuid4()
    item.catalog_item_id = catalog_item.id
    item.quantity = quantity
    return item


# ================================================================================
# Tests for format_rules.py
# ================================================================================


class TestFormatRules:
    """Tests for format rules constants and functions."""

    def test_get_format_rules_standard(self) -> None:
        """Test getting Standard format rules."""
        rules = get_format_rules("standard")
        assert rules is not None
        assert rules.format_name == "Standard"
        assert rules.min_main_deck == 60
        assert rules.max_copies == 4
        assert rules.requires_commander is False

    def test_get_format_rules_commander(self) -> None:
        """Test getting Commander format rules."""
        rules = get_format_rules("commander")
        assert rules is not None
        assert rules.format_name == "Commander"
        assert rules.min_main_deck == 99
        assert rules.max_main_deck == 99
        assert rules.max_copies == 1  # Singleton
        assert rules.requires_commander is True

    def test_get_format_rules_case_insensitive(self) -> None:
        """Test that format name lookup is case insensitive."""
        assert get_format_rules("MODERN") is not None
        assert get_format_rules("Modern") is not None
        assert get_format_rules("modern") is not None

    def test_get_format_rules_unknown_returns_none(self) -> None:
        """Test that unknown format returns None."""
        assert get_format_rules("unknown_format") is None
        assert get_format_rules("notarealformat") is None

    def test_all_formats_defined(self) -> None:
        """Test that all DeckFormat enum values have rules."""
        for fmt in DeckFormat:
            rules = get_format_rules(fmt.value)
            assert rules is not None, f"Missing rules for {fmt.value}"

    def test_is_basic_land_standard_lands(self) -> None:
        """Test basic land detection."""
        assert is_basic_land("Plains") is True
        assert is_basic_land("Island") is True
        assert is_basic_land("Swamp") is True
        assert is_basic_land("Mountain") is True
        assert is_basic_land("Forest") is True

    def test_is_basic_land_snow_lands(self) -> None:
        """Test snow-covered basic land detection."""
        assert is_basic_land("Snow-Covered Plains") is True
        assert is_basic_land("Snow-Covered Island") is True
        assert is_basic_land("Snow-Covered Wastes") is False  # Not in list

    def test_is_basic_land_non_basic(self) -> None:
        """Test non-basic lands return False."""
        assert is_basic_land("Dual Land") is False
        assert is_basic_land("Shock Land") is False
        assert is_basic_land("Lightning Bolt") is False

    def test_basic_lands_frozenset_complete(self) -> None:
        """Test that BASIC_LANDS contains expected lands."""
        assert "Plains" in BASIC_LANDS
        assert "Island" in BASIC_LANDS
        assert "Wastes" in BASIC_LANDS
        assert len(BASIC_LANDS) >= 11  # 5 basics + 5 snow + wastes

    def test_modern_banned_contains_known_cards(self) -> None:
        """Test that Modern ban list contains known banned cards."""
        rules = get_format_rules("modern")
        assert rules is not None
        assert "Splinter Twin" in rules.banned_cards
        assert "Oko, Thief of Crowns" in rules.banned_cards

    def test_commander_banned_no_sol_ring(self) -> None:
        """Test that Sol Ring is NOT banned in Commander (fixed in Fase 1)."""
        rules = get_format_rules("commander")
        assert rules is not None
        assert "Sol Ring" not in rules.banned_cards

    def test_commander_banned_contains_known_cards(self) -> None:
        """Test that Commander ban list contains known banned cards."""
        rules = get_format_rules("commander")
        assert rules is not None
        assert "Black Lotus" in rules.banned_cards
        assert "Ancestral Recall" in rules.banned_cards

    def test_vintage_has_restricted_cards(self) -> None:
        """Test that Vintage has restricted cards."""
        rules = get_format_rules("vintage")
        assert rules is not None
        assert len(rules.restricted_cards) > 0
        assert "Black Lotus" in rules.restricted_cards
        assert "Sol Ring" in rules.restricted_cards


# ================================================================================
# Tests for validator.py
# ================================================================================


class TestDeckValidator:
    """Tests for DeckValidator class."""

    @pytest.fixture(autouse=True)
    def mock_rules_client(self):
        """Simula Rules Service no disponible para que todos los tests usen validación local."""
        from library_service.services.rules_client import RulesServiceError

        with patch(
            "library_service.deckbuilder.validator.RulesServiceClient"
        ) as mock_cls:
            mock_client = AsyncMock()
            mock_client.validate_deck.side_effect = RulesServiceError("unavailable")
            mock_client.close = AsyncMock()
            mock_cls.return_value = mock_client
            yield mock_cls

    @pytest.mark.asyncio
    async def test_validate_deck_not_found(
        self, mock_session: AsyncMock
    ) -> None:
        """Test validation returns error when deck not found."""
        mock_session.get = AsyncMock(return_value=None)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "standard")

        assert result.is_valid is False
        assert any(i.code == "DECK_NOT_FOUND" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_unknown_format(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation returns error for unknown format."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Mock execute to return empty deck items (format check happens first)
        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "nonexistent_format")

        assert result.is_valid is False
        # Either UNKNOWN_FORMAT from Rules Service or fallback local validation
        assert any(i.code in ("UNKNOWN_FORMAT", "FORMAT_NOT_FOUND") for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_deck_too_small(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches deck that's too small."""
        sample_deck.format_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Create a deck with only 50 cards (Standard needs 60)
        bolt = make_catalog_item("Lightning Bolt")
        bolt_item = make_library_item(bolt, quantity=50)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[(bolt_item, bolt)])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "standard")

        assert result.is_valid is False
        assert any(i.code == "DECK_TOO_SMALL" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_deck_too_large_commander(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches Commander deck that's too large."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Commander max is 99 cards
        bolt = make_catalog_item("Lightning Bolt")
        bolt_item = make_library_item(bolt, quantity=105)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[(bolt_item, bolt)])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        assert result.is_valid is False
        assert any(i.code == "DECK_TOO_LARGE" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_too_many_copies(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches too many copies of a card."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Standard allows max 4 copies
        bolt = make_catalog_item("Lightning Bolt")
        bolt_item = make_library_item(bolt, quantity=8)

        # Add 52 basic lands to reach 60 cards
        mountain = make_catalog_item("Mountain", type_line="Basic Land — Mountain")
        mountain_item = make_library_item(mountain, quantity=52)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (bolt_item, bolt),
            (mountain_item, mountain),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "standard")

        assert result.is_valid is False
        assert any(i.code == "TOO_MANY_COPIES" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_basic_lands_exempt_from_copy_limit(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test that basic lands are exempt from copy limits."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # 20 Mountains is fine (basic land)
        mountain = make_catalog_item("Mountain", type_line="Basic Land — Mountain")
        mountain_item = make_library_item(mountain, quantity=20)

        # 4 Lightning Bolts (legal)
        bolt = make_catalog_item("Lightning Bolt")
        bolt_item = make_library_item(bolt, quantity=4)

        # 9 different cards with 4 copies each = 36 (legal)
        deck_items = [(mountain_item, mountain), (bolt_item, bolt)]
        for i in range(9):
            card = make_catalog_item(f"Card {i}")
            item = make_library_item(card, quantity=4)
            deck_items.append((item, card))

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=deck_items)
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "standard")

        # No copy limit issues (20 mountains is fine for basic lands)
        assert not any(i.code == "TOO_MANY_COPIES" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_banned_card(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches banned cards via local fallback."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Splinter Twin is banned in Modern
        twin = make_catalog_item("Splinter Twin", type_line="Enchantment — Aura")
        twin_item = make_library_item(twin, quantity=4)

        # Add 56 more cards
        other = make_catalog_item("Other Card")
        other_item = make_library_item(other, quantity=56)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (twin_item, twin),
            (other_item, other),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "modern")

        assert result.is_valid is False
        assert any(i.code == "BANNED_CARD" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_commander_missing(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches missing commander in Commander format."""
        sample_deck.commander_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Valid 99 card deck but no commander
        bolt = make_catalog_item("Lightning Bolt")
        bolt_item = make_library_item(bolt, quantity=99)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[(bolt_item, bolt)])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        assert result.is_valid is False
        assert any(i.code == "MISSING_COMMANDER" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_commander_not_legendary(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches commander that's not a Legendary Creature."""
        # Create a non-legendary creature as "commander"
        non_legend = make_catalog_item(
            "Lightning Bolt",  # Not a creature at all
            type_line="Instant",
        )
        sample_deck.commander_id = non_legend.id
        mock_session.get = AsyncMock(return_value=sample_deck)

        bolt_item = make_library_item(non_legend, quantity=99)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[(bolt_item, non_legend)])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        assert result.is_valid is False
        assert any(i.code == "INVALID_COMMANDER" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_commander_legendary_creature_ok(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation passes for valid Legendary Creature commander."""
        # Create a valid commander
        commander = make_catalog_item(
            "Elesh Norn, Grand Cenobite",
            type_line="Legendary Creature — Phyrexian Praetor",
            cmc=7.0,
            colors=["W"],
            mana_cost="{5}{W}{W}",
        )
        sample_deck.commander_id = commander.id
        mock_session.get = AsyncMock(return_value=sample_deck)

        # 99 card deck + commander
        commander_item = make_library_item(commander, quantity=1)
        other = make_catalog_item("Other Card")
        other_item = make_library_item(other, quantity=98)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (commander_item, commander),
            (other_item, other),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        # Should NOT have INVALID_COMMANDER issue
        assert not any(i.code == "INVALID_COMMANDER" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_color_identity_violation(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches cards outside commander's color identity."""
        # Commander: mono-white (W only)
        commander = make_catalog_item(
            "Elesh Norn, Grand Cenobite",
            type_line="Legendary Creature — Phyrexian Praetor",
            cmc=7.0,
            colors=["W"],
            color_identity=["W"],
            mana_cost="{5}{W}{W}",
        )
        sample_deck.commander_id = commander.id
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Lightning Bolt is RED - outside mono-white identity
        bolt = make_catalog_item(
            "Lightning Bolt",
            type_line="Instant",
            cmc=1.0,
            colors=["R"],
            color_identity=["R"],
            mana_cost="{R}",
        )
        commander_item = make_library_item(commander, quantity=1)
        bolt_item = make_library_item(bolt, quantity=98)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (commander_item, commander),
            (bolt_item, bolt),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        assert result.is_valid is False
        assert any(i.code == "COLOR_IDENTITY_VIOLATION" for i in result.issues)

        # Check issue details
        color_issue = next(i for i in result.issues if i.code == "COLOR_IDENTITY_VIOLATION")
        assert color_issue.details["card_name"] == "Lightning Bolt"
        assert "R" in color_issue.details["outside_colors"]

    @pytest.mark.asyncio
    async def test_validate_color_identity_within_identity(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation passes for cards within commander's color identity."""
        # Commander: Esper (WUB)
        commander = make_catalog_item(
            "Oloro, Ageless Ascetic",
            type_line="Legendary Creature — Giant Soldier",
            cmc=5.0,
            colors=["W", "U", "B"],
            color_identity=["W", "U", "B"],
            mana_cost="{3}{W}{U}{B}",
        )
        sample_deck.commander_id = commander.id
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Swords to Plowshares is WHITE - within WUB
        swords = make_catalog_item(
            "Swords to Plowshares",
            type_line="Instant",
            cmc=1.0,
            colors=["W"],
            color_identity=["W"],
            mana_cost="{W}",
        )
        # Counterspell is BLUE - within WUB
        counter = make_catalog_item(
            "Counterspell",
            type_line="Instant",
            cmc=2.0,
            colors=["U"],
            color_identity=["U"],
            mana_cost="{U}{U}",
        )
        # Thoughtseize is BLACK - within WUB
        seize = make_catalog_item(
            "Thoughtseize",
            type_line="Sorcery",
            cmc=1.0,
            colors=["B"],
            color_identity=["B"],
            mana_cost="{B}",
        )

        commander_item = make_library_item(commander, quantity=1)
        swords_item = make_library_item(swords, quantity=33)
        counter_item = make_library_item(counter, quantity=33)
        seize_item = make_library_item(seize, quantity=33)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (commander_item, commander),
            (swords_item, swords),
            (counter_item, counter),
            (seize_item, seize),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        # Should NOT have COLOR_IDENTITY_VIOLATION
        assert not any(i.code == "COLOR_IDENTITY_VIOLATION" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_color_identity_colorless_allowed(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test that colorless cards can go in any commander deck."""
        # Commander: mono-red (R only)
        commander = make_catalog_item(
            "Krenko, Mob Boss",
            type_line="Legendary Creature — Goblin Warrior",
            cmc=4.0,
            colors=["R"],
            color_identity=["R"],
            mana_cost="{2}{R}{R}",
        )
        sample_deck.commander_id = commander.id
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Sol Ring is colorless - allowed in any deck
        sol_ring = make_catalog_item(
            "Sol Ring",
            type_line="Artifact",
            cmc=1.0,
            colors=[],
            color_identity=[],  # Empty = colorless
            mana_cost="{1}",
        )
        # Lightning Bolt is red - within mono-red
        bolt = make_catalog_item(
            "Lightning Bolt",
            type_line="Instant",
            cmc=1.0,
            colors=["R"],
            color_identity=["R"],
            mana_cost="{R}",
        )

        commander_item = make_library_item(commander, quantity=1)
        sol_ring_item = make_library_item(sol_ring, quantity=1)
        bolt_item = make_library_item(bolt, quantity=97)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (commander_item, commander),
            (sol_ring_item, sol_ring),
            (bolt_item, bolt),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        # Should NOT have COLOR_IDENTITY_VIOLATION
        # Colorless cards are always allowed
        assert not any(i.code == "COLOR_IDENTITY_VIOLATION" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_color_identity_multicolor_card(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test multicolor card validation against commander identity."""
        # Commander: Jeskai (URW)
        commander = make_catalog_item(
            "Narset, Enlightened Master",
            type_line="Legendary Creature — Human Monk",
            cmc=6.0,
            colors=["U", "R", "W"],
            color_identity=["U", "R", "W"],
            mana_cost="{3}{U}{R}{W}",
        )
        sample_deck.commander_id = commander.id
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Lightning Helix is RW - within URW
        helix = make_catalog_item(
            "Lightning Helix",
            type_line="Instant",
            cmc=3.0,
            colors=["R", "W"],
            color_identity=["R", "W"],
            mana_cost="{R}{W}",
        )
        # Electrolyze is UR - within URW
        electrolyze = make_catalog_item(
            "Electrolyze",
            type_line="Instant",
            cmc=3.0,
            colors=["U", "R"],
            color_identity=["U", "R"],
            mana_cost="{1}{U}{R}",
        )
        # Doom Blade is B - OUTSIDE URW
        doom_blade = make_catalog_item(
            "Doom Blade",
            type_line="Instant",
            cmc=2.0,
            colors=["B"],
            color_identity=["B"],
            mana_cost="{1}{B}",
        )

        commander_item = make_library_item(commander, quantity=1)
        helix_item = make_library_item(helix, quantity=32)
        electrolyze_item = make_library_item(electrolyze, quantity=33)
        doom_blade_item = make_library_item(doom_blade, quantity=33)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (commander_item, commander),
            (helix_item, helix),
            (electrolyze_item, electrolyze),
            (doom_blade_item, doom_blade),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "commander")

        # Should have COLOR_IDENTITY_VIOLATION for Doom Blade
        assert result.is_valid is False
        color_issues = [i for i in result.issues if i.code == "COLOR_IDENTITY_VIOLATION"]
        assert len(color_issues) == 1
        assert color_issues[0].details["card_name"] == "Doom Blade"

    @pytest.mark.asyncio
    async def test_validate_restricted_card_vintage(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation catches restricted cards with >1 copy in Vintage."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Black Lotus is restricted in Vintage (max 1 copy)
        lotus = make_catalog_item(
            "Black Lotus",
            type_line="Artifact",
            cmc=0.0,
            colors=[],
            mana_cost="{0}",
        )
        lotus_item = make_library_item(lotus, quantity=2)  # 2 copies = error

        # Add 58 more cards
        other = make_catalog_item("Other Card")
        other_item = make_library_item(other, quantity=58)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (lotus_item, lotus),
            (other_item, other),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "vintage")

        assert result.is_valid is False
        assert any(i.code == "RESTRICTED_CARD" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_stats_built_correctly(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test that validation builds correct stats."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        bolt_item = make_library_item(bolt, quantity=4)

        bear = make_catalog_item("Grizzly Bears", type_line="Creature — Bear", cmc=2.0, colors=["G"])
        bear_item = make_library_item(bear, quantity=4)

        mountain = make_catalog_item("Mountain", type_line="Basic Land — Mountain", cmc=0.0, colors=[])
        mountain_item = make_library_item(mountain, quantity=52)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (bolt_item, bolt),
            (bear_item, bear),
            (mountain_item, mountain),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "standard")

        assert result.total_cards == 60
        assert result.unique_cards == 3
        assert "R" in result.stats["color_distribution"]
        assert "G" in result.stats["color_distribution"]


# ================================================================================
# Tests for analyzer.py
# ================================================================================


class TestDeckAnalyzer:
    """Tests for DeckAnalyzer class."""

    @pytest.mark.asyncio
    async def test_analyze_deck_not_found(
        self, mock_session: AsyncMock
    ) -> None:
        """Test analysis returns None when deck not found."""
        mock_session.get = AsyncMock(return_value=None)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is None

    @pytest.mark.asyncio
    async def test_analyze_mana_curve(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test mana curve calculation."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Cards at different CMCs
        one_drop = make_catalog_item("One Drop", type_line="Creature", cmc=1.0)
        one_item = make_library_item(one_drop, quantity=4)

        two_drop = make_catalog_item("Two Drop", type_line="Creature", cmc=2.0)
        two_item = make_library_item(two_drop, quantity=4)

        # Lands should be excluded from mana curve
        mountain = make_catalog_item("Mountain", type_line="Land", cmc=0.0)
        mountain_item = make_library_item(mountain, quantity=10)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (one_item, one_drop),
            (two_item, two_drop),
            (mountain_item, mountain),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is not None
        assert len(result.mana_curve) == 8  # 0-7+

        # Find CMC 1 and 2 in the curve
        cmc_1 = next((p for p in result.mana_curve if p.cmc == 1), None)
        cmc_2 = next((p for p in result.mana_curve if p.cmc == 2), None)
        cmc_0 = next((p for p in result.mana_curve if p.cmc == 0), None)

        assert cmc_1 is not None
        assert cmc_1.count == 4

        assert cmc_2 is not None
        assert cmc_2.count == 4

        # Land is excluded from curve, so CMC 0 should have 0 spells
        assert cmc_0 is not None
        assert cmc_0.count == 0

    @pytest.mark.asyncio
    async def test_analyze_average_cmc(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test average CMC calculation (excludes lands)."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # 4x 1-drop, 4x 2-drop = avg CMC 1.5
        one_drop = make_catalog_item("One Drop", type_line="Creature", cmc=1.0)
        one_item = make_library_item(one_drop, quantity=4)

        two_drop = make_catalog_item("Two Drop", type_line="Creature", cmc=2.0)
        two_item = make_library_item(two_drop, quantity=4)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (one_item, one_drop),
            (two_item, two_drop),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is not None
        assert result.average_cmc == 1.5

    @pytest.mark.asyncio
    async def test_analyze_color_distribution(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test color distribution calculation.

        Lands are excluded from color distribution (they have no mana cost).
        Colorless non-land cards are counted as 'C'.
        """
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Red card
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        bolt_item = make_library_item(bolt, quantity=4)

        # Blue card
        counter = make_catalog_item("Counterspell", type_line="Instant", cmc=2.0, colors=["U"])
        counter_item = make_library_item(counter, quantity=4)

        # Colorless land - should be EXCLUDED from color distribution
        wastes = make_catalog_item("Wastes", type_line="Land", cmc=0.0, colors=[])
        wastes_item = make_library_item(wastes, quantity=8)

        # Colorless artifact - should be INCLUDED as 'C'
        sol_ring = make_catalog_item("Sol Ring", type_line="Artifact", cmc=1.0, colors=[])
        sol_ring_item = make_library_item(sol_ring, quantity=2)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (bolt_item, bolt),
            (counter_item, counter),
            (wastes_item, wastes),
            (sol_ring_item, sol_ring),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is not None
        colors = {c.color: c.count for c in result.color_distribution}

        # Non-land cards only: 4 R + 4 U + 2 C = 10 total
        assert colors.get("R") == 4
        assert colors.get("U") == 4
        assert colors.get("C") == 2  # Colorless artifact, NOT the 8 lands

        # Percentages should be based on 10 non-land cards
        color_by_code = {c.color: c for c in result.color_distribution}
        assert color_by_code["R"].percentage == 40.0  # 4/10 * 100
        assert color_by_code["U"].percentage == 40.0  # 4/10 * 100
        assert color_by_code["C"].percentage == 20.0  # 2/10 * 100

    @pytest.mark.asyncio
    async def test_analyze_color_identity(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test color identity extraction (WUBRG order)."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Multiple colors
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        bolt_item = make_library_item(bolt, quantity=1)

        sword = make_catalog_item("Swords to Plowshares", type_line="Instant", cmc=1.0, colors=["W"])
        sword_item = make_library_item(sword, quantity=1)

        thoughtseize = make_catalog_item("Thoughtseize", type_line="Sorcery", cmc=1.0, colors=["B"])
        thoughtseize_item = make_library_item(thoughtseize, quantity=1)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (bolt_item, bolt),
            (sword_item, sword),
            (thoughtseize_item, thoughtseize),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is not None
        # Should be in WUBRG order
        assert result.color_identity == ["W", "B", "R"]

    @pytest.mark.asyncio
    async def test_analyze_multicolor_percentages_dont_exceed_100(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test that multicolor cards don't cause color percentages to exceed 100%.

        Bug #13 fix: The denominator should be non-land cards only.
        Multicolor cards count toward each color, but the % represents
        "what % of spells use this color", not "% of total cards".
        """
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Monocolor: 4 red instants
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        bolt_item = make_library_item(bolt, quantity=4)

        # Multicolor: 4 gold spells (R+W)
        lightning_helix = make_catalog_item("Lightning Helix", type_line="Instant", cmc=3.0, colors=["R", "W"])
        helix_item = make_library_item(lightning_helix, quantity=4)

        # Lands: 12 lands (should be excluded from color %)
        mountain = make_catalog_item("Mountain", type_line="Land", cmc=0.0, colors=["R"])
        mountain_item = make_library_item(mountain, quantity=12)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (bolt_item, bolt),
            (helix_item, lightning_helix),
            (mountain_item, mountain),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is not None

        # Non-land cards: 4 mono-red + 4 multicolor = 8 total
        # R count: 4 (bolt) + 4 (helix) = 8
        # W count: 4 (helix) = 4
        # Percentages based on 8 non-land cards:
        #   R: 8/8 = 100%
        #   W: 4/8 = 50%
        colors = {c.color: c for c in result.color_distribution}
        assert colors["R"].count == 8
        assert colors["R"].percentage == 100.0  # All spells use red
        assert colors["W"].count == 4
        assert colors["W"].percentage == 50.0  # Half of spells use white

        # Most importantly: R% + W% is 150%, but this is CORRECT behavior
        # because it represents "spell color requirements", not "card distribution"
        # Each color % is independent: 100% of spells need R, 50% need W

    @pytest.mark.asyncio
    async def test_analyze_type_distribution(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test type distribution calculation."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        creature = make_catalog_item("Bear", type_line="Creature — Bear", cmc=2.0)
        creature_item = make_library_item(creature, quantity=10)

        instant = make_catalog_item("Bolt", type_line="Instant", cmc=1.0)
        instant_item = make_library_item(instant, quantity=8)

        sorcery = make_catalog_item("Death", type_line="Sorcery", cmc=2.0)
        sorcery_item = make_library_item(sorcery, quantity=6)

        land = make_catalog_item("Mountain", type_line="Land", cmc=0.0)
        land_item = make_library_item(land, quantity=18)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (creature_item, creature),
            (instant_item, instant),
            (sorcery_item, sorcery),
            (land_item, land),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is not None
        types = {t.type_name: t.count for t in result.type_distribution}

        assert types.get("Creature") == 10
        assert types.get("Instant") == 8
        assert types.get("Sorcery") == 6
        assert types.get("Land") == 18

    @pytest.mark.asyncio
    async def test_analyze_counts(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test creature/land/spell counts."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        creature = make_catalog_item("Bear", type_line="Creature — Bear", cmc=2.0)
        creature_item = make_library_item(creature, quantity=20)

        instant = make_catalog_item("Bolt", type_line="Instant", cmc=1.0)
        instant_item = make_library_item(instant, quantity=10)

        sorcery = make_catalog_item("Death", type_line="Sorcery", cmc=2.0)
        sorcery_item = make_library_item(sorcery, quantity=10)

        land = make_catalog_item("Mountain", type_line="Land", cmc=0.0)
        land_item = make_library_item(land, quantity=20)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[
            (creature_item, creature),
            (instant_item, instant),
            (sorcery_item, sorcery),
            (land_item, land),
        ])
        mock_session.execute = AsyncMock(return_value=mock_result)

        analyzer = DeckAnalyzer(mock_session)
        result = await analyzer.analyze(uuid.uuid4())

        assert result is not None
        assert result.creature_count == 20
        assert result.land_count == 20
        assert result.spell_count == 20  # Instants + Sorceries
        assert result.total_cards == 60


# ================================================================================
# Tests for suggester.py
# ================================================================================


class TestDeckSuggester:
    """Tests for DeckSuggester class.

    Los tests de esta clase usan heurísticas locales como fallback.
    El Vector Service se mockea como no disponible via autouse fixture.
    """

    @pytest.fixture(autouse=True)
    def mock_vector_unavailable(self, monkeypatch: Any) -> None:
        """Mockear VectorServiceClient como no disponible para todos los tests de esta clase."""
        from library_service.services.vector_client import VectorServiceError
        import library_service.deckbuilder.suggester as suggester_module

        def _raise(*args: Any, **kwargs: Any) -> None:
            raise VectorServiceError("Vector Service no disponible en tests")

        monkeypatch.setattr(suggester_module, "VectorServiceClient", _raise)

    @pytest.mark.asyncio
    async def test_suggest_deck_not_found(
        self, mock_session: AsyncMock
    ) -> None:
        """Test suggestions returns None when deck not found."""
        mock_session.get = AsyncMock(return_value=None)

        suggester = DeckSuggester(mock_session)
        result = await suggester.suggest(uuid.uuid4())

        assert result is None

    @pytest.mark.asyncio
    async def test_suggest_returns_suggestions(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test that suggester returns DeckSuggestions for existing deck."""
        sample_deck.format_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Deck with Lightning Bolt (red)
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        bolt_item = make_library_item(bolt, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(bolt_item, bolt)])

        # Mock empty results for other queries (staples, lands)
        mock_empty_scalars = MagicMock()
        mock_empty_scalars.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        # Mock for collection availability - create fresh mocks for each query
        def make_empty_result():
            m = MagicMock()
            m.__iter__ = MagicMock(return_value=iter([]))
            return m

        # Note: collection suggestions are skipped when available_ids is empty
        mock_session.execute = AsyncMock(side_effect=[
            mock_deck_items,  # deck items
            make_empty_result(),  # available items (collection availability)
            make_empty_result(),  # deck items in other decks (collection availability)
            mock_empty_scalars,  # staples (empty)
            mock_empty_scalars,  # utility lands (empty)
            mock_empty_scalars,  # creature fill (empty)
        ])

        suggester = DeckSuggester(mock_session)
        result = await suggester.suggest(uuid.uuid4())

        # Result exists
        assert result is not None
        assert result.deck_name == "Test Deck"
        assert result.current_card_count == 4

    @pytest.mark.asyncio
    async def test_suggest_filters_banned_cards_staples(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test que el suggester filtra cartas baneadas usando Rules Service."""
        sample_deck.format_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Deck with a red card to establish color identity
        shock = make_catalog_item("Shock", type_line="Instant", cmc=1.0, colors=["R"])
        shock_item = make_library_item(shock, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(shock_item, shock)])

        # Create a banned card (Splinter Twin in Modern) and a legal card
        twin = make_catalog_item("Splinter Twin", type_line="Enchantment — Aura")
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])

        mock_staples = MagicMock()
        mock_staples.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[twin, bolt])))

        mock_empty = MagicMock()
        mock_empty.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        # Mock for collection availability
        mock_empty_result = MagicMock()
        mock_empty_result.__iter__ = MagicMock(return_value=iter([]))

        mock_session.execute = AsyncMock(side_effect=[
            mock_deck_items,  # deck items (with red card)
            mock_empty_result,  # available items
            mock_empty_result,  # deck items in other decks
            mock_empty,  # collection suggestions (empty)
            mock_staples,  # staples query
            mock_empty,  # utility lands
            mock_empty,  # creature fill
        ])

        # Rules Service devuelve bans de Modern
        with patch(
            "library_service.deckbuilder.suggester.RulesServiceClient",
            autospec=True,
        ) as mock_rules_cls:
            mock_rules_client = AsyncMock()
            mock_rules_client.get_banned_cards = AsyncMock(
                return_value=frozenset(["Splinter Twin", "Oko, Thief of Crowns"])
            )
            mock_rules_cls.return_value = mock_rules_client

            suggester = DeckSuggester(mock_session)
            result = await suggester.suggest(uuid.uuid4(), format_name="modern")

        assert result is not None
        # Splinter Twin should be filtered out because it's banned in Modern
        suggested_names = [s.card_name for s in result.suggestions]
        assert "Splinter Twin" not in suggested_names
        # Lightning Bolt should be included (red staple, deck is red)
        assert "Lightning Bolt" in suggested_names

    @pytest.mark.asyncio
    async def test_suggest_falls_back_to_local_rules_when_service_unavailable(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test que el suggester usa reglas locales si Rules Service no está disponible."""
        from library_service.services.rules_client import RulesServiceError

        sample_deck.format_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        shock = make_catalog_item("Shock", type_line="Instant", cmc=1.0, colors=["R"])
        shock_item = make_library_item(shock, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(shock_item, shock)])

        twin = make_catalog_item("Splinter Twin", type_line="Enchantment — Aura")
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])

        mock_staples = MagicMock()
        mock_staples.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[twin, bolt])))

        mock_empty = MagicMock()
        mock_empty.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        mock_empty_result = MagicMock()
        mock_empty_result.__iter__ = MagicMock(return_value=iter([]))

        mock_session.execute = AsyncMock(side_effect=[
            mock_deck_items,
            mock_empty_result,
            mock_empty_result,
            mock_empty,
            mock_staples,
            mock_empty,
            mock_empty,
        ])

        # Rules Service no disponible → fallback a reglas locales
        with patch(
            "library_service.deckbuilder.suggester.RulesServiceClient",
            autospec=True,
        ) as mock_rules_cls:
            mock_rules_client = AsyncMock()
            mock_rules_client.get_banned_cards = AsyncMock(
                side_effect=RulesServiceError("Rules service unavailable")
            )
            mock_rules_cls.return_value = mock_rules_client

            suggester = DeckSuggester(mock_session)
            result = await suggester.suggest(uuid.uuid4(), format_name="modern")

        assert result is not None
        # Splinter Twin is banned in Modern local rules → should be filtered
        suggested_names = [s.card_name for s in result.suggestions]
        assert "Splinter Twin" not in suggested_names
        assert "Lightning Bolt" in suggested_names

    @pytest.mark.asyncio
    async def test_suggest_categories_assigned_staples(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test that staple suggestions get STAPLE category."""
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Empty deck
        mock_empty_deck = MagicMock()
        mock_empty_deck.all = MagicMock(return_value=[])

        # Staple suggestion
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        mock_staples = MagicMock()
        mock_staples.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[bolt])))

        mock_empty = MagicMock()
        mock_empty.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        # Mock for library lookup and collection availability (empty deck)
        mock_library = MagicMock()
        mock_library.scalar_one_or_none = MagicMock(return_value=None)
        mock_empty_result = MagicMock()
        mock_empty_result.__iter__ = MagicMock(return_value=iter([]))

        mock_session.execute = AsyncMock(side_effect=[
            mock_empty_deck,
            mock_library,
            mock_empty_result,
            mock_empty_result,
            mock_empty,
            mock_staples,
            mock_empty,
            mock_empty,
        ])

        suggester = DeckSuggester(mock_session)
        result = await suggester.suggest(uuid.uuid4())

        assert result is not None
        # Check that suggestions have categories
        for s in result.suggestions:
            assert isinstance(s.category, SuggestionCategory)

    @pytest.mark.asyncio
    async def test_suggest_categories_assigned_utility_lands(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test that utility land suggestions get UTILITY category."""
        sample_deck.format_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Deck with one card (so we pass the "has cards" check)
        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        bolt_item = make_library_item(bolt, quantity=1)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(bolt_item, bolt)])

        # No staples found
        mock_staples = MagicMock()
        mock_staples.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        # Utility land
        wasteland = make_catalog_item("Wasteland", type_line="Land", cmc=0.0, colors=[])
        mock_lands = MagicMock()
        mock_lands.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[wasteland])))

        mock_empty = MagicMock()
        mock_empty.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        # Mock for collection availability - create fresh mocks for each query
        def make_empty_result():
            m = MagicMock()
            m.__iter__ = MagicMock(return_value=iter([]))
            return m

        # Note: collection suggestions are skipped when available_ids is empty
        # So we don't include a mock for that query
        mock_session.execute = AsyncMock(side_effect=[
            mock_deck_items,
            make_empty_result(),  # available items
            make_empty_result(),  # deck items in other decks
            mock_staples,
            mock_lands,
            mock_empty,
        ])

        suggester = DeckSuggester(mock_session)
        result = await suggester.suggest(uuid.uuid4())

        assert result is not None
        # Wasteland should have UTILITY category
        wasteland_suggestion = next(
            (s for s in result.suggestions if s.card_name == "Wasteland"),
            None
        )
        assert wasteland_suggestion is not None, "Wasteland should be in suggestions"
        assert wasteland_suggestion.category == SuggestionCategory.UTILITY


class TestSuggestionCategory:
    """Tests for SuggestionCategory enum."""

    def test_category_values(self) -> None:
        """Test that all expected categories exist."""
        assert SuggestionCategory.STAPLE.value == "staple"
        assert SuggestionCategory.MANA_FIXING.value == "mana_fixing"
        assert SuggestionCategory.CREATURE_FILL.value == "creature_fill"
        assert SuggestionCategory.UTILITY.value == "utility"

    def test_category_is_string_enum(self) -> None:
        """Test that category can be used as string."""
        assert str(SuggestionCategory.STAPLE) == "SuggestionCategory.STAPLE"
        assert SuggestionCategory.STAPLE == "staple"  # str enum comparison


class TestSuggestedCard:
    """Tests for SuggestedCard dataclass."""

    def test_suggested_card_creation(self) -> None:
        """Test creating a SuggestedCard."""
        card = SuggestedCard(
            card_name="Lightning Bolt",
            catalog_item_id="__REDACTADO_TOKEN__",
            reason="Format staple",
            relevance_score=0.8,
            category=SuggestionCategory.STAPLE,
            type_line="Instant",
            mana_cost="{R}",
            image_uri="https://example.com/bolt.jpg",
        )

        assert card.card_name == "Lightning Bolt"
        assert card.category == SuggestionCategory.STAPLE
        assert card.relevance_score == 0.8

    def test_suggested_card_default_category(self) -> None:
        """Test that default category is STAPLE."""
        card = SuggestedCard(
            card_name="Test Card",
            catalog_item_id="xyz",
            reason="Test",
            relevance_score=0.5,
        )

        assert card.category == SuggestionCategory.STAPLE


# ================================================================================
# Tests para búsqueda semántica del DeckSuggester
# ================================================================================


class TestDeckSuggesterSemantic:
    """Tests para la integración con Vector Service del DeckSuggester.

    Estos tests mockean VectorServiceClient con respuestas controladas
    para verificar el flujo semántico completo.
    """

    def _make_vector_item(
        self,
        catalog_id: str,
        name: str,
        similarity: float = 0.85,
        type_line: str = "Creature",
        mana_cost: str = "{2}{G}",
    ) -> dict:
        return {
            "id": catalog_id,
            "canonical_name": name,
            "similarity": similarity,
            "type_line": type_line,
            "mana_cost": mana_cost,
            "image_uri": f"https://img.example.com/{name.lower().replace(' ', '-')}.jpg",
            "set_code": "ELD",
            "rarity": "rare",
        }

    @pytest.mark.asyncio
    async def test_uses_commander_oracle_as_query(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """VectorServiceClient.search recibe el oracle text del comandante."""
        import library_service.deckbuilder.suggester as suggester_module

        phage_oracle = (
            "Phage the Untouchable can't be countered. "
            "When Phage the Untouchable deals combat damage to a player, "
            "that player loses the game."
        )
        commander_id = uuid.uuid4()
        sample_deck.format_id = None
        sample_deck.commander_id = commander_id
        mock_session.get = AsyncMock(return_value=sample_deck)

        phage = make_catalog_item(
            "Phage the Untouchable",
            type_line="Legendary Creature — Avatar Minion",
            cmc=7.0,
            colors=["B"],
            oracle_text=phage_oracle,
        )
        phage.id = commander_id

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[])

        mock_commander = MagicMock()
        mock_commander.scalar_one_or_none = MagicMock(return_value=phage)

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        # Orden: deck items → lib_stmt → commander lookup (en _build_queries)
        mock_session.execute = AsyncMock(
            side_effect=[mock_deck_items, mock_lib, mock_commander]
        )

        captured_queries: list[str] = []

        async def fake_search(query: str, **kwargs: Any) -> list:
            captured_queries.append(query)
            return []

        mock_client = AsyncMock()
        mock_client.search = fake_search
        mock_client.close = AsyncMock()

        monkeypatch.setattr(suggester_module, "VectorServiceClient", lambda: mock_client)

        suggester = DeckSuggester(mock_session)
        await suggester.suggest(uuid.uuid4())

        assert len(captured_queries) >= 1
        assert "Phage" in captured_queries[0] or "combat damage" in captured_queries[0]

    @pytest.mark.asyncio
    async def test_oracle_text_cleaned_before_query(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """El reminder text entre paréntesis se elimina del oracle text."""
        import library_service.deckbuilder.suggester as suggester_module

        oracle_with_reminder = (
            "Flying (This creature can only be blocked by creatures with flying or reach). "
            "When this creature enters the battlefield, draw a card."
        )
        commander_id = uuid.uuid4()
        sample_deck.format_id = None
        sample_deck.commander_id = commander_id
        mock_session.get = AsyncMock(return_value=sample_deck)

        commander = make_catalog_item(
            "Test Commander",
            type_line="Legendary Creature",
            colors=["U", "W"],
            oracle_text=oracle_with_reminder,
        )
        commander.id = commander_id

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[])

        mock_commander_result = MagicMock()
        mock_commander_result.scalar_one_or_none = MagicMock(return_value=commander)

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        # Orden: deck items → lib_stmt → commander lookup (en _build_queries)
        mock_session.execute = AsyncMock(
            side_effect=[mock_deck_items, mock_lib, mock_commander_result]
        )

        captured_queries: list[str] = []

        async def fake_search(query: str, **kwargs: Any) -> list:
            captured_queries.append(query)
            return []

        mock_client = AsyncMock()
        mock_client.search = fake_search
        mock_client.close = AsyncMock()

        monkeypatch.setattr(suggester_module, "VectorServiceClient", lambda: mock_client)

        suggester = DeckSuggester(mock_session)
        await suggester.suggest(uuid.uuid4())

        assert len(captured_queries) >= 1
        assert "This creature can only be blocked" not in captured_queries[0]
        assert "enters the battlefield" in captured_queries[0]

    @pytest.mark.asyncio
    async def test_multi_query_bonus_raises_score(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """Una carta que aparece en 2 queries tiene score mayor que una que aparece en 1."""
        import library_service.deckbuilder.suggester as suggester_module

        sample_deck.format_id = None
        sample_deck.commander_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        cat1 = make_catalog_item(
            "Llanowar Elves", type_line="Creature — Elf", cmc=1.0, colors=["G"],
            oracle_text="{T}: Add {G}.",
        )
        cat2 = make_catalog_item(
            "Birds of Paradise", type_line="Creature — Bird", cmc=1.0, colors=["G"],
            oracle_text="{T}: Add one mana of any color.",
        )
        item1 = make_library_item(cat1, quantity=4)
        item2 = make_library_item(cat2, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(item1, cat1), (item2, cat2)])

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        mock_session.execute = AsyncMock(side_effect=[mock_deck_items, mock_lib])

        doubling_id = str(uuid.uuid4())
        torpor_id = str(uuid.uuid4())
        call_count = 0

        async def fake_search(query: str, **kwargs: Any) -> list:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return [
                    self._make_vector_item(doubling_id, "Doubling Season", similarity=0.85),
                    self._make_vector_item(torpor_id, "Torpor Orb", similarity=0.80),
                ]
            return [
                self._make_vector_item(doubling_id, "Doubling Season", similarity=0.80),
            ]

        mock_client = AsyncMock()
        mock_client.search = fake_search
        mock_client.close = AsyncMock()

        monkeypatch.setattr(suggester_module, "VectorServiceClient", lambda: mock_client)

        suggester = DeckSuggester(mock_session)
        result = await suggester.suggest(uuid.uuid4())

        assert result is not None
        doubling = next((s for s in result.suggestions if "Doubling" in s.card_name), None)
        torpor = next((s for s in result.suggestions if "Torpor" in s.card_name), None)

        assert doubling is not None
        assert torpor is not None
        assert doubling.relevance_score > torpor.relevance_score

    @pytest.mark.asyncio
    async def test_already_in_deck_cards_filtered(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """Las cartas ya en el mazo no aparecen en sugerencias semánticas."""
        import library_service.deckbuilder.suggester as suggester_module

        sample_deck.format_id = None
        sample_deck.commander_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        bolt = make_catalog_item(
            "Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"],
            oracle_text="Lightning Bolt deals 3 damage to any target.",
        )
        bolt_item = make_library_item(bolt, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(bolt_item, bolt)])

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        mock_session.execute = AsyncMock(side_effect=[mock_deck_items, mock_lib])

        async def fake_search(query: str, **kwargs: Any) -> list:
            return [
                self._make_vector_item(str(bolt.id), "Lightning Bolt", similarity=0.90),
                self._make_vector_item(str(uuid.uuid4()), "Chain Lightning", similarity=0.82),
            ]

        mock_client = AsyncMock()
        mock_client.search = fake_search
        mock_client.close = AsyncMock()

        monkeypatch.setattr(suggester_module, "VectorServiceClient", lambda: mock_client)

        suggester = DeckSuggester(mock_session)
        result = await suggester.suggest(uuid.uuid4())

        assert result is not None
        assert not any(s.card_name == "Lightning Bolt" for s in result.suggestions)
        assert any("Chain Lightning" in s.card_name for s in result.suggestions)

    @pytest.mark.asyncio
    async def test_fallback_to_heuristics_on_vector_error(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """VectorServiceError hace fallback a heurísticas locales."""
        import library_service.deckbuilder.suggester as suggester_module
        from library_service.services.vector_client import VectorServiceError

        sample_deck.format_id = None
        sample_deck.commander_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        bolt = make_catalog_item("Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"])
        bolt_item = make_library_item(bolt, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(bolt_item, bolt)])

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        staple = make_catalog_item("Chain Lightning", type_line="Instant", cmc=1.0, colors=["R"])
        mock_staples = MagicMock()
        mock_staples.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[staple])))

        mock_empty = MagicMock()
        mock_empty.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        mock_session.execute = AsyncMock(
            side_effect=[mock_deck_items, mock_lib, mock_staples, mock_empty, mock_empty]
        )

        def _raise_error() -> None:
            raise VectorServiceError("Sin conexión")

        monkeypatch.setattr(suggester_module, "VectorServiceClient", _raise_error)

        suggester = DeckSuggester(mock_session)
        result = await suggester.suggest(uuid.uuid4())

        assert result is not None
        assert isinstance(result, DeckSuggestions)
        assert any(s.card_name == "Chain Lightning" for s in result.suggestions)

    @pytest.mark.asyncio
    async def test_gap_query_for_low_ramp_deck(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """Un mazo sin ramp genera una Query C con 'ramp'."""
        import library_service.deckbuilder.suggester as suggester_module

        sample_deck.format_id = None
        sample_deck.commander_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        bolt = make_catalog_item(
            "Lightning Bolt", type_line="Instant", cmc=1.0, colors=["R"],
            oracle_text="Lightning Bolt deals 3 damage to any target.",
        )
        bolt_item = make_library_item(bolt, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(bolt_item, bolt)])

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        mock_session.execute = AsyncMock(side_effect=[mock_deck_items, mock_lib])

        captured_queries: list[str] = []

        async def fake_search(query: str, **kwargs: Any) -> list:
            captured_queries.append(query)
            return []

        mock_client = AsyncMock()
        mock_client.search = fake_search
        mock_client.close = AsyncMock()

        monkeypatch.setattr(suggester_module, "VectorServiceClient", lambda: mock_client)

        suggester = DeckSuggester(mock_session)
        await suggester.suggest(uuid.uuid4())

        assert any("ramp" in q.lower() for q in captured_queries)

    @pytest.mark.asyncio
    async def test_no_gap_query_when_ramp_ok(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """Un mazo con suficiente ramp no genera una Query C de ramp."""
        import library_service.deckbuilder.suggester as suggester_module

        sample_deck.format_id = None
        sample_deck.commander_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        cultivate = make_catalog_item(
            "Cultivate", type_line="Sorcery", cmc=3.0, colors=["G"],
            oracle_text="Search your library for up to two basic land cards.",
        )
        cultivate_item = make_library_item(cultivate, quantity=10)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(cultivate_item, cultivate)])

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        mock_session.execute = AsyncMock(side_effect=[mock_deck_items, mock_lib])

        captured_queries: list[str] = []

        async def fake_search(query: str, **kwargs: Any) -> list:
            captured_queries.append(query)
            return []

        mock_client = AsyncMock()
        mock_client.search = fake_search
        mock_client.close = AsyncMock()

        monkeypatch.setattr(suggester_module, "VectorServiceClient", lambda: mock_client)

        suggester = DeckSuggester(mock_session)
        await suggester.suggest(uuid.uuid4())

        # No debe haber query con "mana ramp" (hay suficiente ramp)
        assert not any("mana ramp" in q.lower() for q in captured_queries)

    @pytest.mark.asyncio
    async def test_color_filter_passed_to_vector(
        self, mock_session: AsyncMock, sample_deck: MagicMock, monkeypatch: Any
    ) -> None:
        """Los colores del mazo se pasan al VectorServiceClient como filtro."""
        import library_service.deckbuilder.suggester as suggester_module

        sample_deck.format_id = None
        sample_deck.commander_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        elf = make_catalog_item(
            "Llanowar Elves", type_line="Creature — Elf", cmc=1.0,
            colors=["G"], color_identity=["G"],
            oracle_text="{T}: Add {G}.",
        )
        elf_item = make_library_item(elf, quantity=4)

        mock_deck_items = MagicMock()
        mock_deck_items.all = MagicMock(return_value=[(elf_item, elf)])

        mock_lib = MagicMock()
        mock_lib.scalar_one_or_none = MagicMock(return_value=None)

        mock_session.execute = AsyncMock(side_effect=[mock_deck_items, mock_lib])

        captured_kwargs: list[dict] = []

        async def fake_search(query: str, **kwargs: Any) -> list:
            captured_kwargs.append(kwargs)
            return []

        mock_client = AsyncMock()
        mock_client.search = fake_search
        mock_client.close = AsyncMock()

        monkeypatch.setattr(suggester_module, "VectorServiceClient", lambda: mock_client)

        suggester = DeckSuggester(mock_session)
        await suggester.suggest(uuid.uuid4())

        assert len(captured_kwargs) >= 1
        for kw in captured_kwargs:
            assert kw.get("colors") is not None
            assert "G" in kw["colors"]
