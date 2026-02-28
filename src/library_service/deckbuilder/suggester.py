"""Deck Suggester - Suggests cards for deck improvement."""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mtcg_common.db.catalog import CatalogItem, Game
from library_service.db.models import Deck, LibraryItem

logger = logging.getLogger(__name__)


@dataclass
class SuggestedCard:
    """A suggested card for the deck."""

    card_name: str
    catalog_item_id: str
    reason: str
    relevance_score: float  # 0-1, higher is better
    type_line: str | None = None
    mana_cost: str | None = None
    image_uri: str | None = None


@dataclass
class DeckSuggestions:
    """Complete deck suggestions result."""

    deck_id: str
    deck_name: str
    current_card_count: int
    suggestions: list[SuggestedCard] = field(default_factory=list)

    # Categories of suggestions
    mana_curve_suggestions: list[SuggestedCard] = field(default_factory=list)
    color_balance_suggestions: list[SuggestedCard] = field(default_factory=list)
    archetype_suggestions: list[SuggestedCard] = field(default_factory=list)


class DeckSuggester:
    """Suggests cards to improve a deck.

    This is a basic implementation that provides __REDACTADO_PASSWORDS__ suggestions based on:
    - Color identity matching
    - Missing archetypal cards (basic staples)
    - Mana curve smoothing

    A full implementation would use:
    - Vector similarity search for archetype matching
    - Machine learning for synergies
    - Card interaction analysis
    """

    # Basic staples by color (simplified list)
    COLOR_STAPLES: dict[str, list[str]] = {
        "W": ["Swords to Plowshares", "Path to Exile", "Wrath of God", "Day of Judgment"],
        "U": ["Counterspell", "Mana Drain", "Brainstorm", "Ponder", "Force of Will"],
        "B": ["Thoughtseize", "Inquisition of Kozilek", "Fatal Push", "Dark Ritual"],
        "R": ["Lightning Bolt", "Chain Lightning", "Abrade", "Blood Moon"],
        "G": ["Birds of Paradise", "Llanowar Elves", "Nature's Claim", "Cultivate"],
        "C": ["Sol Ring", "Mana Crypt", "Arcane Signet"],  # Colorless staples
    }

    # Utility lands commonly played
    UTILITY_LANDS: list[str] = [
        "Strip Mine", "Wasteland", "Ghost Quarter", "Field of Ruin",
        "Mutavault", "Blinkmoth Nexus", "Inkmoth Nexus",
        "Academy Ruins", "Buried Ruin", "Inventors' Fair",
    ]

    def __init__(self, session: AsyncSession) -> None:
        """Initialize suggester.

        Args:
            session: Database session
        """
        self._session = session

    async def suggest(
        self,
        deck_id: UUID,
        limit: int = 10,
        include_owned: bool = True,
    ) -> DeckSuggestions | None:
        """Generate card suggestions for a deck.

        Args:
            deck_id: Deck UUID
            limit: Maximum suggestions to return
            include_owned: Include cards user already owns (in collection)

        Returns:
            DeckSuggestions if deck found, None otherwise
        """
        # Fetch deck
        deck = await self._session.get(Deck, deck_id)
        if deck is None:
            return None

        # Fetch deck items with catalog data
        items_stmt = (
            select(LibraryItem, CatalogItem)
            .join(CatalogItem, LibraryItem.catalog_item_id == CatalogItem.id)
            .where(LibraryItem.deck_id == deck_id)
        )
        result = await self._session.execute(items_stmt)
        deck_items = result.all()

        # Build current deck data
        current_cards: set[str] = set()
        total_cards = 0
        color_identity: set[str] = set()

        for item, catalog in deck_items:
            current_cards.add(catalog.canonical_name)
            total_cards += item.quantity
            colors = catalog.get_colors() if hasattr(catalog, 'get_colors') else []
            color_identity.update(colors)

        # Generate suggestions
        all_suggestions: list[SuggestedCard] = []

        # 1. Color staples not in deck
        staple_suggestions = await self._suggest_color_staples(
            color_identity, current_cards, limit // 2
        )
        all_suggestions.extend(staple_suggestions)

        # 2. Utility lands
        if len(current_cards) > 0:  # Only if deck has cards
            land_suggestions = await self._suggest_utility_lands(current_cards, 2)
            all_suggestions.extend(land_suggestions)

        # 3. Fill gaps based on deck composition
        gap_suggestions = await self._suggest_fill_gaps(
            deck_items, current_cards, color_identity, limit // 4
        )
        all_suggestions.extend(gap_suggestions)

        # Deduplicate and sort by relevance
        seen_names: set[str] = set()
        unique_suggestions = []
        for s in sorted(all_suggestions, key=lambda x: x.relevance_score, reverse=True):
            if s.card_name not in seen_names and s.card_name not in current_cards:
                seen_names.add(s.card_name)
                unique_suggestions.append(s)

        # Limit results
        final_suggestions = unique_suggestions[:limit]

        return DeckSuggestions(
            deck_id=str(deck.id),
            deck_name=deck.name,
            current_card_count=total_cards,
            suggestions=final_suggestions,
            mana_curve_suggestions=[s for s in final_suggestions if "mana" in s.reason.lower()][:3],
            color_balance_suggestions=[s for s in final_suggestions if "staple" in s.reason.lower()][:3],
            archetype_suggestions=[s for s in final_suggestions if "synergy" in s.reason.lower()][:3],
        )

    async def _suggest_color_staples(
        self,
        color_identity: set[str],
        current_cards: set[str],
        limit: int,
    ) -> list[SuggestedCard]:
        """Suggest color staples not currently in deck."""
        suggestions: list[SuggestedCard] = []

        # Get staples for deck colors
        relevant_staples: list[str] = []
        for color in color_identity:
            if color in self.COLOR_STAPLES:
                relevant_staples.extend(self.COLOR_STAPLES[color])

        # Also include colorless staples
        relevant_staples.extend(self.COLOR_STAPLES.get("C", []))

        # Query catalog for staple info
        if relevant_staples:
            stmt = select(CatalogItem).where(
                CatalogItem.canonical_name.in_(relevant_staples)
            ).distinct(CatalogItem.canonical_name)
            result = await self._session.execute(stmt)
            catalog_items = result.scalars().all()

            for catalog in catalog_items:
                if catalog.canonical_name not in current_cards:
                    suggestions.append(SuggestedCard(
                        card_name=catalog.canonical_name,
                        catalog_item_id=str(catalog.id),
                        reason=f"Format staple for {', '.join(color_identity)} deck",
                        relevance_score=0.8,
                        type_line=catalog.type_line,
                        mana_cost=catalog.mana_cost,
                        image_uri=catalog.image_uri,
                    ))

        return suggestions[:limit]

    async def _suggest_utility_lands(
        self,
        current_cards: set[str],
        limit: int,
    ) -> list[SuggestedCard]:
        """Suggest utility lands."""
        suggestions: list[SuggestedCard] = []

        # Query catalog for utility lands
        stmt = select(CatalogItem).where(
            CatalogItem.canonical_name.in_(self.UTILITY_LANDS)
        ).distinct(CatalogItem.canonical_name)
        result = await self._session.execute(stmt)
        catalog_items = result.scalars().all()

        for catalog in catalog_items:
            if catalog.canonical_name not in current_cards:
                suggestions.append(SuggestedCard(
                    card_name=catalog.canonical_name,
                    catalog_item_id=str(catalog.id),
                    reason="Utility land for mana fixing or disruption",
                    relevance_score=0.6,
                    type_line=catalog.type_line,
                    mana_cost=catalog.mana_cost,
                    image_uri=catalog.image_uri,
                ))

        return suggestions[:limit]

    async def _suggest_fill_gaps(
        self,
        deck_items: list,
        current_cards: set[str],
        color_identity: set[str],
        limit: int,
    ) -> list[SuggestedCard]:
        """Suggest cards to fill gaps in deck composition."""
        suggestions: list[SuggestedCard] = []

        # Analyze current composition
        type_counts: dict[str, int] = {}
        cmc_sum = 0
        cmc_count = 0

        for item, catalog in deck_items:
            type_line = catalog.type_line or ""
            quantity = item.quantity

            # Count types
            for t in ["Creature", "Instant", "Sorcery", "Artifact", "Enchantment", "Land"]:
                if t in type_line:
                    type_counts[t] = type_counts.get(t, 0) + quantity
                    break

            # Sum CMC (non-lands)
            if "Land" not in type_line:
                cmc_sum += float(catalog.cmc or 0) * quantity
                cmc_count += quantity

        avg_cmc = cmc_sum / cmc_count if cmc_count > 0 else 0

        # Suggest based on gaps
        # Low creature count? Suggest creatures
        creature_count = type_counts.get("Creature", 0)

        if creature_count < 15 and "Creature" not in current_cards:
            # Find efficient creatures in deck colors
            stmt = (
                select(CatalogItem)
                .where(CatalogItem.type_line.ilike("%Creature%"))
                .where(CatalogItem.cmc <= 3)
                .where(CatalogItem.game == Game.MTG)
                .limit(10)
            )
            result = await self._session.execute(stmt)
            creatures = result.scalars().all()

            for catalog in creatures:
                if catalog.canonical_name not in current_cards:
                    # Use get_colors() method from CatalogItem
                    card_colors = catalog.get_colors() if hasattr(catalog, 'get_colors') else []
                    # Check color identity match
                    if not card_colors or all(c in color_identity for c in card_colors):
                        suggestions.append(SuggestedCard(
                            card_name=catalog.canonical_name,
                            catalog_item_id=str(catalog.id),
                            reason="Low-cost creature for early board presence",
                            relevance_score=0.5,
                            type_line=catalog.type_line,
                            mana_cost=catalog.mana_cost,
                            image_uri=catalog.image_uri,
                        ))
                        if len(suggestions) >= limit:
                            break

        return suggestions[:limit]


__all__ = ["DeckSuggester", "DeckSuggestions", "SuggestedCard"]
