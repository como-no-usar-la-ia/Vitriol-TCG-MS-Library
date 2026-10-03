"""Unit tests for deckbuilder module.

Tests for validator, analyzer, suggester, and format_rules.
Uses mocks to avoid database dependencies.
"""

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import Deck
from library_service.deckbuilder import (
    DeckAnalyzer,
    DeckSuggester,
    DeckSuggestions,
    DeckValidator,
    SuggestedCard,
    SuggestionCategory,
)
from mtcg_common.db.catalog import CatalogItem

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
# Tests for format_rules.py — ELIMINADO
# format_rules.py fue eliminado en el refactor del validador (Gap 2).
# Toda la lógica de reglas ahora vive en el Rules Service (data-driven).
# ================================================================================


# ================================================================================
# Tests for validator.py
# ================================================================================


class TestDeckValidator:
    """Tests for DeckValidator — delegación al Rules Service."""

    @pytest.fixture(autouse=True)
    def mock_rules_client(self):
        """Mock RulesServiceClient con respuesta exitosa por defecto."""
        with patch(
            "library_service.deckbuilder.validator.RulesServiceClient"
        ) as mock_cls:
            mock_client = AsyncMock()
            mock_client.validate_deck = AsyncMock(return_value={
                "valid": True,
                "format": "standard",
                "game": "mtg",
                "errors": [],
                "warnings": [],
                "stats": {},
            })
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
    async def test_validate_no_format_assigned(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test validation returns error when deck has no format."""
        sample_deck.format_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        validator = DeckValidator(mock_session)
        result = await validator.validate(uuid.uuid4(), "standard")

        assert result.is_valid is False
        assert any(i.code == "UNKNOWN_FORMAT" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_rules_service_unavailable(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test RULES_SERVICE_UNAVAILABLE cuando el servicio no responde."""
        from library_service.services.rules_client import RulesServiceError

        sample_deck.format_id = None
        mock_session.get = AsyncMock(return_value=sample_deck)

        with patch(
            "library_service.deckbuilder.validator.RulesServiceClient"
        ) as mock_cls:
            mock_client = AsyncMock()
            mock_client.validate_deck.side_effect = RulesServiceError("timeout")
            mock_client.close = AsyncMock()
            mock_cls.return_value = mock_client

            # Necesitamos que _get_format_info_from_id devuelva algo
            format_uuid = uuid.uuid4()
            sample_deck.format_id = format_uuid
            mock_format_row = MagicMock()
            mock_format_row.__getitem__ = lambda s, k: ("standard", "mtg")[k]
            mock_result = MagicMock()
            mock_result.all = MagicMock(return_value=[])
            mock_result.one_or_none = MagicMock(return_value=("standard", "mtg"))
            mock_session.execute = AsyncMock(return_value=mock_result)

            validator = DeckValidator(mock_session)
            result = await validator.validate(uuid.uuid4())

        assert result.is_valid is False
        assert any(i.code == "RULES_SERVICE_UNAVAILABLE" for i in result.issues)

    @pytest.mark.asyncio
    async def test_validate_delegates_to_rules_service(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test que el validador delega correctamente al Rules Service."""
        format_uuid = uuid.uuid4()
        sample_deck.format_id = format_uuid
        mock_session.get = AsyncMock(return_value=sample_deck)

        mock_result = MagicMock()
        mock_result.all = MagicMock(return_value=[])
        mock_result.one_or_none = MagicMock(return_value=("standard", "mtg"))
        mock_session.execute = AsyncMock(return_value=mock_result)

        with patch(
            "library_service.deckbuilder.validator.RulesServiceClient"
        ) as mock_cls:
            mock_client = AsyncMock()
            mock_client.validate_deck = AsyncMock(return_value={
                "valid": True,
                "format": "Standard",
                "game": "mtg",
                "errors": [],
                "warnings": [],
                "stats": {"total_cards": 0, "unique_cards": 0},
            })
            mock_client.close = AsyncMock()
            mock_cls.return_value = mock_client

            validator = DeckValidator(mock_session)
            result = await validator.validate(uuid.uuid4())

        mock_client.validate_deck.assert_called_once()
        call_kwargs = mock_client.validate_deck.call_args
        assert call_kwargs.kwargs["game_code"] == "mtg"
        assert call_kwargs.kwargs["format_code"] == "standard"
        assert result.is_valid is True

    @pytest.mark.asyncio
    async def test_validate_maps_service_errors(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test que los errores del Rules Service se mapean correctamente."""
        format_uuid = uuid.uuid4()
        sample_deck.format_id = format_uuid
        mock_session.get = AsyncMock(return_value=sample_deck)

        bolt = make_catalog_item("Lightning Bolt")
        bolt_item = make_library_item(bolt, quantity=8)
        mock_items = MagicMock()
        mock_items.all = MagicMock(return_value=[(bolt_item, bolt)])
        mock_items.one_or_none = MagicMock(return_value=("standard", "mtg"))

        # Primera call: format info. Segunda call: deck items
        mock_session.execute = AsyncMock(side_effect=[
            MagicMock(one_or_none=MagicMock(return_value=("standard", "mtg"))),
            mock_items,
        ])

        with patch(
            "library_service.deckbuilder.validator.RulesServiceClient"
        ) as mock_cls:
            mock_client = AsyncMock()
            mock_client.validate_deck = AsyncMock(return_value={
                "valid": False,
                "format": "Standard",
                "game": "mtg",
                "errors": [
                    {
                        "severity": "error",
                        "code": "TOO_MANY_COPIES",
                        "message": "Lightning Bolt has 8 copies",
                        "details": {"card_name": "Lightning Bolt", "actual": 8, "maximum": 4},
                    },
                ],
                "warnings": [],
                "stats": {},
            })
            mock_client.close = AsyncMock()
            mock_cls.return_value = mock_client

            validator = DeckValidator(mock_session)
            result = await validator.validate(uuid.uuid4())

        assert result.is_valid is False
        assert len(result.issues) == 1
        assert result.issues[0].code == "TOO_MANY_COPIES"
        assert result.issues[0].severity == "error"

    @pytest.mark.asyncio
    async def test_validate_maps_service_warnings(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test que los warnings del Rules Service se mapean correctamente."""
        format_uuid = uuid.uuid4()
        sample_deck.format_id = format_uuid
        mock_session.get = AsyncMock(return_value=sample_deck)

        mock_items = MagicMock()
        mock_items.all = MagicMock(return_value=[])
        mock_items.one_or_none = MagicMock(return_value=("standard", "mtg"))

        mock_session.execute = AsyncMock(side_effect=[
            MagicMock(one_or_none=MagicMock(return_value=("standard", "mtg"))),
            mock_items,
        ])

        with patch(
            "library_service.deckbuilder.validator.RulesServiceClient"
        ) as mock_cls:
            mock_client = AsyncMock()
            mock_client.validate_deck = AsyncMock(return_value={
                "valid": True,
                "format": "Standard",
                "game": "mtg",
                "errors": [],
                "warnings": [
                    {
                        "severity": "warning",
                        "code": "DECK_SIZE_BELOW_RECOMMENDED",
                        "message": "Deck has 60 cards, consider adding more",
                        "details": {},
                    },
                ],
                "stats": {},
            })
            mock_client.close = AsyncMock()
            mock_cls.return_value = mock_client

            validator = DeckValidator(mock_session)
            result = await validator.validate(uuid.uuid4())

        assert result.is_valid is True
        assert len(result.issues) == 1
        assert result.issues[0].code == "DECK_SIZE_BELOW_RECOMMENDED"
        assert result.issues[0].severity == "warning"

    @pytest.mark.asyncio
    async def test_validate_passes_card_attributes(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test que los atributos de carta (rarity, subtypes, supertype) se pasan al servicio."""
        format_uuid = uuid.uuid4()
        sample_deck.format_id = format_uuid
        mock_session.get = AsyncMock(return_value=sample_deck)

        # Carta con atributos tipo Lairen
        lairen_card = make_catalog_item("Rey Dragón")
        lairen_card.rarity = "rare"
        lairen_card.attributes = {
            "subtypes": ["Dragón", "Realeza"],
            "supertype": "Realeza",
        }
        item = make_library_item(lairen_card, quantity=1)

        mock_items = MagicMock()
        mock_items.all = MagicMock(return_value=[(item, lairen_card)])
        mock_items.one_or_none = MagicMock(return_value=("guardian", "lairen"))

        mock_session.execute = AsyncMock(side_effect=[
            MagicMock(one_or_none=MagicMock(return_value=("guardian", "lairen"))),
            mock_items,
        ])

        with patch(
            "library_service.deckbuilder.validator.RulesServiceClient"
        ) as mock_cls:
            mock_client = AsyncMock()
            mock_client.validate_deck = AsyncMock(return_value={
                "valid": True,
                "format": "Guardian",
                "game": "lairen",
                "errors": [],
                "warnings": [],
                "stats": {},
            })
            mock_client.close = AsyncMock()
            mock_cls.return_value = mock_client

            validator = DeckValidator(mock_session)
            await validator.validate(uuid.uuid4())

        # Verificar que los atributos Lairen se pasaron al servicio
        call_kwargs = mock_client.validate_deck.call_args.kwargs
        cards_sent = call_kwargs["cards"]
        assert len(cards_sent) == 1
        assert cards_sent[0]["rarity"] == "rare"
        assert cards_sent[0]["subtypes"] == ["Dragón", "Realeza"]
        assert cards_sent[0]["supertype"] == "Realeza"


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
        import library_service.deckbuilder.suggester as suggester_module
        from library_service.services.vector_client import VectorServiceError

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
    async def test_suggest_no_banned_filter_when_service_unavailable(
        self, mock_session: AsyncMock, sample_deck: MagicMock
    ) -> None:
        """Test que sin Rules Service no hay filtro de banned (no hay fallback local)."""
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

        # Rules Service no disponible → no hay filtro de banned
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
        # Sin Rules Service, no hay filtro de banned → Splinter Twin aparece
        suggested_names = [s.card_name for s in result.suggestions]
        assert "Splinter Twin" in suggested_names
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
        assert str(SuggestionCategory.STAPLE) == "staple"
        assert SuggestionCategory.STAPLE == "staple"  # str enum comparison
        assert isinstance(SuggestionCategory.STAPLE, str)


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
