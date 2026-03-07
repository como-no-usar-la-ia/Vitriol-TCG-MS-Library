"""Deck Suggester - Suggests cards for deck improvement."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mtcg_common.db.catalog import CatalogItem, GameFormat
from library_service.db.models import Deck, LibraryItem, UserLibrary
from library_service.db.repository import LibraryRepository
from library_service.deckbuilder.format_rules import get_format_rules
from library_service.services.rules_client import RulesServiceClient

logger = logging.getLogger(__name__)


class SuggestionCategory(str, Enum):
    """Categories for card suggestions."""
    STAPLE = "staple"
    MANA_FIXING = "mana_fixing"
    CREATURE_FILL = "creature_fill"
    UTILITY = "utility"


@dataclass
class DeckReference:
    """Reference to a deck where a card is used."""

    deck_id: str
    deck_name: str
    quantity: int


@dataclass
class SuggestedCard:
    """A suggested card for the deck."""

    card_name: str
    catalog_item_id: str
    reason: str
    relevance_score: float  # 0-1, higher is better
    category: SuggestionCategory = SuggestionCategory.STAPLE
    type_line: str | None = None
    mana_cost: str | None = None
    image_uri: str | None = None

    # Collection availability
    in_collection: bool = False
    available_count: int = 0  # Copias sueltas disponibles (sin deck_id)
    other_decks: list[DeckReference] = field(default_factory=list)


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
        format_name: str | None = None,
    ) -> DeckSuggestions | None:
        """Generate card suggestions for a deck.

        Prioriza cartas que el usuario ya posee en su colección.

        Args:
            deck_id: Deck UUID
            limit: Maximum suggestions to return
            include_owned: Include cards user already owns (in collection)
            format_name: Format to filter banned cards (uses deck's format if None)

        Returns:
            DeckSuggestions if deck found, None otherwise
        """
        # Fetch deck
        deck = await self._session.get(Deck, deck_id)
        if deck is None:
            return None

        # Get format rules for banned card filtering
        format_to_use = format_name or await self._get_format_name_from_id(deck.format_id)
        rules = get_format_rules(format_to_use) if format_to_use else None

        # Obtain banned cards from Rules Service (authoritative), fallback to local
        banned_cards: frozenset[str] = frozenset()
        if format_to_use:
            try:
                rules_client = RulesServiceClient()
                banned_cards = await rules_client.get_banned_cards("mtg", format_to_use)
            except Exception:
                banned_cards = rules.banned_cards if rules else frozenset()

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
        current_catalog_ids: set[str] = set()
        total_cards = 0
        color_identity: set[str] = set()

        for item, catalog in deck_items:
            current_cards.add(catalog.canonical_name)
            current_catalog_ids.add(str(catalog.id))
            total_cards += item.quantity
            colors = catalog.get_color_identity() if hasattr(catalog, 'get_color_identity') else []
            color_identity.update(colors)

        # Get library_id from first deck item or from deck's user
        library_id = None
        if deck_items:
            library_id = deck_items[0][0].library_id
        else:
            # Deck is empty, find user's library
            lib_stmt = select(UserLibrary).where(
                UserLibrary.tenant_id == deck.tenant_id,
                UserLibrary.user_id == deck.user_id,
            )
            lib_result = await self._session.execute(lib_stmt)
            library = lib_result.scalar_one_or_none()
            if library:
                library_id = library.id

        # Get collection availability
        collection_availability: dict[str, dict] = {}
        if library_id:
            repo = LibraryRepository(self._session)
            collection_availability = await repo.get_collection_availability(
                library_id=library_id,
                exclude_deck_id=deck_id,
            )

        # Generate suggestions from collection first
        all_suggestions: list[SuggestedCard] = []

        # 1. Suggest from user's collection (prioridad)
        collection_suggestions = await self._suggest_from_collection(
            collection_availability=collection_availability,
            current_cards=current_cards,
            current_catalog_ids=current_catalog_ids,
            color_identity=color_identity,
            limit=limit // 2,
            banned_cards=banned_cards,
            game_id=deck.game_id,
        )
        all_suggestions.extend(collection_suggestions)

        # 2. Color staples not in deck (catálogo)
        staple_suggestions = await self._suggest_color_staples(
            color_identity, current_cards, limit // 3, banned_cards, game_id=deck.game_id
        )
        all_suggestions.extend(staple_suggestions)

        # 3. Utility lands
        if len(current_cards) > 0:  # Only if deck has cards
            land_suggestions = await self._suggest_utility_lands(
                current_cards, 2, banned_cards, game_id=deck.game_id
            )
            all_suggestions.extend(land_suggestions)

        # 4. Fill gaps based on deck composition
        gap_suggestions = await self._suggest_fill_gaps(
            deck_items, current_cards, color_identity, limit // 4, deck.game_id
        )
        all_suggestions.extend(gap_suggestions)

        # Apply collection availability to all suggestions
        for s in all_suggestions:
            if s.catalog_item_id in collection_availability:
                avail = collection_availability[s.catalog_item_id]
                s.in_collection = True
                s.available_count = avail.get("available", 0)
                s.other_decks = [
                    DeckReference(
                        deck_id=d["deck_id"],
                        deck_name=d["deck_name"],
                        quantity=d["quantity"],
                    )
                    for d in avail.get("in_decks", [])
                ]

        # Deduplicate and sort by availability + relevance
        # Priority: available > in_other_deck > not_owned
        def sort_key(s: SuggestedCard) -> tuple[int, float]:
            if s.available_count > 0:
                priority = 0  # Available - highest priority
            elif s.other_decks:
                priority = 1  # In other decks
            elif s.in_collection:
                priority = 2  # In collection but all used
            else:
                priority = 3  # Not in collection
            return (priority, -s.relevance_score)

        seen_names: set[str] = set()
        unique_suggestions = []
        for s in sorted(all_suggestions, key=sort_key):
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
            mana_curve_suggestions=[s for s in final_suggestions if s.category == SuggestionCategory.CREATURE_FILL][:3],
            color_balance_suggestions=[s for s in final_suggestions if s.category == SuggestionCategory.STAPLE][:3],
            archetype_suggestions=[s for s in final_suggestions if s.category == SuggestionCategory.UTILITY][:3],
        )

    async def _suggest_from_collection(
        self,
        collection_availability: dict[str, dict],
        current_cards: set[str],
        current_catalog_ids: set[str],
        color_identity: set[str],
        limit: int,
        banned_cards: frozenset[str] = frozenset(),
        game_id: UUID | None = None,
    ) -> list[SuggestedCard]:
        """Sugerir cartas desde la colección del usuario.

        Prioriza cartas disponibles (sin deck_id) que coincidan
        con la identidad de color del mazo.

        Args:
            collection_availability: Dict de disponibilidad por catalog_item_id
            current_cards: Nombres de cartas ya en el mazo
            current_catalog_ids: IDs de catálogo ya en el mazo
            color_identity: Colores del mazo
            limit: Máximo de sugerencias
            rules: Reglas de formato para filtrar bans

        Returns:
            Lista de sugerencias desde la colección
        """
        suggestions: list[SuggestedCard] = []

        # Obtener catalog_item_ids de cartas disponibles
        available_ids = [
            cat_id for cat_id, avail in collection_availability.items()
            if avail.get("available", 0) > 0 and cat_id not in current_catalog_ids
        ]

        if not available_ids:
            return suggestions

        # Query catalog for card info
        from uuid import UUID as PyUUID
        uuids = [PyUUID(cat_id) for cat_id in available_ids]

        stmt = select(CatalogItem).where(CatalogItem.id.in_(uuids))
        if game_id is not None:
            stmt = stmt.where(CatalogItem.game_id == game_id)
        result = await self._session.execute(stmt)
        catalog_items = result.scalars().all()

        for catalog in catalog_items:
            # Skip cards already in deck
            if catalog.canonical_name in current_cards:
                continue
            # Skip banned cards
            if catalog.canonical_name in banned_cards:
                continue

            # Check color match
            card_colors = catalog.get_color_identity() if hasattr(catalog, 'get_color_identity') else []
            if card_colors and not all(c in color_identity for c in card_colors):
                continue

            avail = collection_availability.get(str(catalog.id), {})
            available_count = avail.get("available", 0)

            # Calcular relevance basado en tipo y disponibilidad
            relevance = 0.7
            if "Creature" in (catalog.type_line or ""):
                relevance = 0.8
            elif "Instant" in (catalog.type_line or "") or "Sorcery" in (catalog.type_line or ""):
                relevance = 0.75

            suggestions.append(SuggestedCard(
                card_name=catalog.canonical_name,
                catalog_item_id=str(catalog.id),
                reason=f"Carta en tu colección ({available_count} disponible{'s' if available_count > 1 else ''})",
                relevance_score=relevance,
                category=SuggestionCategory.STAPLE,
                type_line=catalog.type_line,
                mana_cost=catalog.mana_cost,
                image_uri=catalog.image_uri,
                in_collection=True,
                available_count=available_count,
                other_decks=[],  # Se llenará después
            ))

            if len(suggestions) >= limit:
                break

        return suggestions[:limit]

    async def _suggest_color_staples(
        self,
        color_identity: set[str],
        current_cards: set[str],
        limit: int,
        banned_cards: frozenset[str] = frozenset(),
        game_id: UUID | None = None,
    ) -> list[SuggestedCard]:
        """Suggest color staples not currently in deck.

        Args:
            color_identity: Colors of the deck
            current_cards: Cards already in deck
            limit: Max suggestions
            banned_cards: Set of banned card names to filter out
        """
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
            )
            if game_id is not None:
                stmt = stmt.where(CatalogItem.game_id == game_id)
            stmt = stmt.distinct(CatalogItem.canonical_name)
            result = await self._session.execute(stmt)
            catalog_items = result.scalars().all()

            for catalog in catalog_items:
                # Skip cards already in deck
                if catalog.canonical_name in current_cards:
                    continue
                # Skip banned cards in this format
                if catalog.canonical_name in banned_cards:
                    continue
                suggestions.append(SuggestedCard(
                    card_name=catalog.canonical_name,
                    catalog_item_id=str(catalog.id),
                    reason=f"Format staple for {', '.join(color_identity)} deck",
                    relevance_score=0.8,
                    category=SuggestionCategory.STAPLE,
                    type_line=catalog.type_line,
                    mana_cost=catalog.mana_cost,
                    image_uri=catalog.image_uri,
                ))

        return suggestions[:limit]

    async def _suggest_utility_lands(
        self,
        current_cards: set[str],
        limit: int,
        banned_cards: frozenset[str] = frozenset(),
        game_id: UUID | None = None,
    ) -> list[SuggestedCard]:
        """Suggest utility lands.

        Args:
            current_cards: Cards already in deck
            limit: Max suggestions
            banned_cards: Set of banned card names to filter out
        """
        suggestions: list[SuggestedCard] = []

        # Query catalog for utility lands
        stmt = select(CatalogItem).where(
            CatalogItem.canonical_name.in_(self.UTILITY_LANDS)
        )
        if game_id is not None:
            stmt = stmt.where(CatalogItem.game_id == game_id)
        stmt = stmt.distinct(CatalogItem.canonical_name)
        result = await self._session.execute(stmt)
        catalog_items = result.scalars().all()

        for catalog in catalog_items:
            # Skip cards already in deck
            if catalog.canonical_name in current_cards:
                continue
            # Skip banned cards in this format
            if catalog.canonical_name in banned_cards:
                continue
            suggestions.append(SuggestedCard(
                card_name=catalog.canonical_name,
                catalog_item_id=str(catalog.id),
                reason="Utility land for mana fixing or disruption",
                relevance_score=0.6,
                category=SuggestionCategory.UTILITY,
                type_line=catalog.type_line,
                mana_cost=catalog.mana_cost,
                image_uri=catalog.image_uri,
            ))

        return suggestions[:limit]

    async def _suggest_fill_gaps(
        self,
        deck_items: Sequence[Any],
        current_cards: set[str],
        color_identity: set[str],
        limit: int,
        game_id: UUID | None = None,
    ) -> list[SuggestedCard]:
        """Suggest cards to fill gaps in deck composition.

        Args:
            deck_items: Items in the deck
            current_cards: Set of card names already in deck
            color_identity: Colors of the deck
            limit: Max suggestions
            game_id: Game UUID to filter suggestions (e.g., MTG cards only)
        """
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

        if creature_count < 15:
            # Find efficient creatures in deck colors, filtered by game
            stmt = (
                select(CatalogItem)
                .where(CatalogItem.type_line.ilike("%Creature%"))
                .where(CatalogItem.cmc <= 3)
            )

            # Filter by game_id if available (ensures MTG-only suggestions for MTG decks)
            if game_id is not None:
                stmt = stmt.where(CatalogItem.game_id == game_id)

            stmt = stmt.limit(10)
            result = await self._session.execute(stmt)
            creatures = result.scalars().all()

            for catalog in creatures:
                if catalog.canonical_name not in current_cards:
                    card_colors = catalog.get_color_identity() if hasattr(catalog, 'get_color_identity') else []
                    # Check color identity match
                    if not card_colors or all(c in color_identity for c in card_colors):
                        suggestions.append(SuggestedCard(
                            card_name=catalog.canonical_name,
                            catalog_item_id=str(catalog.id),
                            reason="Low-cost creature for early board presence",
                            relevance_score=0.5,
                            category=SuggestionCategory.CREATURE_FILL,
                            type_line=catalog.type_line,
                            mana_cost=catalog.mana_cost,
                            image_uri=catalog.image_uri,
                        ))
                        if len(suggestions) >= limit:
                            break

        return suggestions[:limit]

    async def _get_format_name_from_id(self, format_id: UUID | None) -> str | None:
        """Get format name from format UUID.

        Args:
            format_id: Format UUID from deck.format_id

        Returns:
            Format name string or None if not found
        """
        if format_id is None:
            return None

        stmt = select(GameFormat).where(GameFormat.id == format_id)
        result = await self._session.execute(stmt)
        game_format = result.scalar_one_or_none()

        return game_format.name if game_format else None


__all__ = ["DeckSuggester", "DeckSuggestions", "SuggestedCard", "SuggestionCategory", "DeckReference"]
