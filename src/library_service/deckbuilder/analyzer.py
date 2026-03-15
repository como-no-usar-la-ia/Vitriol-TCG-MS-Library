"""Deck Analyzer - Analyzes deck composition and statistics."""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from mtcg_common.db.catalog import CatalogItem
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import Deck, DeckCard
from library_service.deckbuilder.stats import (
    calculate_type_counts,
)

logger = logging.getLogger(__name__)


@dataclass
class ManaCurvePoint:
    """Single point in mana curve."""

    cmc: int
    count: int
    cards: list[str] = field(default_factory=list)


@dataclass
class ColorDistribution:
    """Color distribution in deck."""

    color: str
    count: int
    percentage: float
    symbols: str  # Mana symbols representation


@dataclass
class TypeDistribution:
    """Card type distribution."""

    type_name: str
    count: int
    percentage: float


@dataclass
class DeckAnalysis:
    """Complete deck analysis result."""

    deck_id: str
    deck_name: str
    total_cards: int
    unique_cards: int

    # Mana curve
    mana_curve: list[ManaCurvePoint]
    average_cmc: float

    # Colors
    color_distribution: list[ColorDistribution]
    color_identity: list[str]  # All colors in the deck

    # Types
    type_distribution: list[TypeDistribution]

    # Price (if available)
    estimated_price_usd: float | None

    # Commander info
    commander: str | None = None

    # Additional stats
    land_count: int = 0
    creature_count: int = 0
    spell_count: int = 0  # Instants + Sorceries
    non_land_permanents: int = 0


class DeckAnalyzer:
    """Analyzes deck composition and provides statistics."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize analyzer.

        Args:
            session: Database session
        """
        self._session = session

    async def analyze(self, deck_id: UUID) -> DeckAnalysis | None:
        """Analyze a deck's composition.

        Args:
            deck_id: Deck UUID

        Returns:
            DeckAnalysis if deck found, None otherwise
        """
        # Fetch deck
        deck = await self._session.get(Deck, deck_id)
        if deck is None:
            return None

        # Fetch deck composition from DeckCard (lista abstracta del mazo)
        items_stmt = (
            select(DeckCard, CatalogItem)
            .join(CatalogItem, DeckCard.catalog_item_id == CatalogItem.id)
            .where(DeckCard.deck_id == deck_id)
            .where(DeckCard.is_sideboard.is_(False))
        )
        result = await self._session.execute(items_stmt)
        deck_items = result.all()

        # Aggregate data
        total_cards = 0
        cards_by_name: dict[str, dict] = {}

        for deck_card, catalog in deck_items:
            name = catalog.canonical_name
            if name not in cards_by_name:
                cards_by_name[name] = {
                    "quantity": 0,
                    "catalog": catalog,
                }
            cards_by_name[name]["quantity"] += deck_card.quantity
            total_cards += deck_card.quantity

        # Calculate mana curve
        mana_curve = self._calculate_mana_curve(cards_by_name)
        avg_cmc = self._calculate_average_cmc(cards_by_name, total_cards)

        # Calculate color distribution
        color_dist = self._calculate_color_distribution(cards_by_name, total_cards)
        color_identity = self._calculate_color_identity(cards_by_name)

        # Calculate type distribution
        type_dist = self._calculate_type_distribution(cards_by_name, total_cards)

        # Get commander name
        commander_name = None
        if deck.commander_id:
            for name, data in cards_by_name.items():
                if data["catalog"].id == deck.commander_id:
                    commander_name = name
                    break

        # Count specific types
        land_count = sum(
            d["quantity"] for d in cards_by_name.values()
            if "Land" in (d["catalog"].type_line or "")
        )
        creature_count = sum(
            d["quantity"] for d in cards_by_name.values()
            if "Creature" in (d["catalog"].type_line or "")
        )
        spell_count = sum(
            d["quantity"] for d in cards_by_name.values()
            if any(t in (d["catalog"].type_line or "") for t in ["Instant", "Sorcery"])
        )
        non_land_permanents = sum(
            d["quantity"] for d in cards_by_name.values()
            if "Land" not in (d["catalog"].type_line or "") and
            any(t in (d["catalog"].type_line or "") for t in
                ["Creature", "Artifact", "Enchantment", "Planeswalker"])
        )

        # Estimated price
        estimated_price = None
        if deck.estimated_price:
            estimated_price = deck.estimated_price / 100.0  # Convert cents to dollars

        return DeckAnalysis(
            deck_id=str(deck.id),
            deck_name=deck.name,
            total_cards=total_cards,
            unique_cards=len(cards_by_name),
            mana_curve=mana_curve,
            average_cmc=avg_cmc,
            color_distribution=color_dist,
            color_identity=color_identity,
            type_distribution=type_dist,
            estimated_price_usd=estimated_price,
            commander=commander_name,
            land_count=land_count,
            creature_count=creature_count,
            spell_count=spell_count,
            non_land_permanents=non_land_permanents,
        )

    def _calculate_mana_curve(
        self,
        cards: dict[str, dict],
    ) -> list[ManaCurvePoint]:
        """Calculate mana curve (CMC distribution)."""
        cmc_data: dict[int, dict] = {}

        for name, data in cards.items():
            catalog = data["catalog"]
            quantity = data["quantity"]

            # Skip lands (CMC 0 but not spells)
            type_line = catalog.type_line or ""
            if "Land" in type_line:
                continue

            cmc = int(float(catalog.cmc or 0))
            # Cap at 7+ for curve display
            display_cmc = min(cmc, 7)

            if display_cmc not in cmc_data:
                cmc_data[display_cmc] = {"count": 0, "cards": []}

            cmc_data[display_cmc]["count"] += quantity
            if name not in cmc_data[display_cmc]["cards"]:
                cmc_data[display_cmc]["cards"].append(name)

        # Build curve from 0 to 7+
        curve = []
        for cmc in range(8):
            data = cmc_data.get(cmc, {"count": 0, "cards": []})
            curve.append(ManaCurvePoint(
                cmc=cmc if cmc < 7 else 7,  # 7 represents 7+
                count=data["count"],
                cards=data["cards"][:5],  # Limit to 5 card names
            ))

        return curve

    def _calculate_average_cmc(
        self,
        cards: dict[str, dict],
        total_cards: int,
    ) -> float:
        """Calculate average CMC (excluding lands)."""
        total_cmc = 0
        total_non_land = 0

        for data in cards.values():
            catalog = data["catalog"]
            quantity = data["quantity"]
            type_line = catalog.type_line or ""

            if "Land" in type_line:
                continue

            cmc = float(catalog.cmc or 0)
            total_cmc += cmc * quantity
            total_non_land += quantity

        if total_non_land == 0:
            return 0.0

        return round(total_cmc / total_non_land, 2)

    def _calculate_color_distribution(
        self,
        cards: dict[str, dict],
        total_cards: int,
    ) -> list[ColorDistribution]:
        """Calculate color distribution.

        The percentage represents what % of non-land spells require each color.
        Multicolor cards count toward each of their colors.
        Denominator is total non-land cards (lands don't have mana costs).
        """
        color_counts: dict[str, int] = {"W": 0, "U": 0, "B": 0, "R": 0, "G": 0, "C": 0}
        color_symbols = {"W": "{W}", "U": "{U}", "B": "{B}", "R": "{R}", "G": "{G}", "C": "{C}"}
        total_non_land = 0

        for data in cards.values():
            catalog = data["catalog"]
            quantity = data["quantity"]
            type_line = catalog.type_line or ""

            # Skip lands - they don't have mana costs
            if "Land" in type_line:
                continue

            total_non_land += quantity

            # Use get_colors() method from CatalogItem
            colors = catalog.get_colors() if hasattr(catalog, 'get_colors') else (catalog.colors or [])
            if not colors:
                # Colorless
                color_counts["C"] += quantity
            else:
                for color in colors:
                    if color in color_counts:
                        color_counts[color] += quantity

        # Build distribution (only non-zero colors)
        distribution = []
        for color, count in color_counts.items():
            if count > 0:
                # Use non-land cards as denominator for meaningful percentages
                percentage = (count / total_non_land * 100) if total_non_land > 0 else 0
                distribution.append(ColorDistribution(
                    color=color,
                    count=count,
                    percentage=round(percentage, 1),
                    symbols=color_symbols[color],
                ))

        # Sort by count descending
        distribution.sort(key=lambda x: x.count, reverse=True)

        return distribution

    def _calculate_color_identity(
        self,
        cards: dict[str, dict],
    ) -> list[str]:
        """Calculate deck color identity (all colors present)."""
        colors: set[str] = set()

        for data in cards.values():
            catalog = data["catalog"]
            # Use get_colors() method from CatalogItem
            card_colors = catalog.get_colors() if hasattr(catalog, 'get_colors') else (catalog.colors or [])
            colors.update(card_colors)

        # Sort in WUBRG order
        wubrg_order = ["W", "U", "B", "R", "G"]
        sorted_colors = [c for c in wubrg_order if c in colors]

        return sorted_colors

    def _calculate_type_distribution(
        self,
        cards: dict[str, dict],
        total_cards: int,
    ) -> list[TypeDistribution]:
        """Calculate card type distribution.

        Uses shared calculation from stats module for raw counts,
        then adds percentage calculation.
        """
        # Use shared calculation for raw counts
        type_counts = calculate_type_counts(cards)

        # Build distribution with percentages
        distribution = []
        for type_name, count in type_counts.items():
            percentage = (count / total_cards * 100) if total_cards > 0 else 0
            distribution.append(TypeDistribution(
                type_name=type_name,
                count=count,
                percentage=round(percentage, 1),
            ))

        # Sort by count descending
        distribution.sort(key=lambda x: x.count, reverse=True)

        return distribution


__all__ = [
    "DeckAnalyzer",
    "DeckAnalysis",
    "ManaCurvePoint",
    "ColorDistribution",
    "TypeDistribution",
]
