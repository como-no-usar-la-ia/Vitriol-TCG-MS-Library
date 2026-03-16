"""Deck Suggester - Suggests cards for deck improvement."""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from uuid import UUID

from mtcg_common.db.catalog import CatalogItem, GameFormat
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import Deck, DeckCard, UserLibrary
from library_service.db.repository import LibraryRepository
from library_service.deckbuilder.format_rules import get_format_rules
from library_service.services.rules_client import RulesServiceClient
from library_service.services.vector_client import VectorServiceClient, VectorServiceError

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


@dataclass
class _SemanticCandidate:
    """Candidato de búsqueda semántica antes de convertir a SuggestedCard."""

    catalog_id: str
    card_name: str
    mana_cost: str | None
    type_line: str | None
    image_uri: str | None
    score: float
    appearances: int = 1


# Umbral de gap: si el mazo tiene menos de estas cantidades, se genera una query de gap
_RAMP_THRESHOLD = 8
_DRAW_THRESHOLD = 8
_REMOVAL_THRESHOLD = 6

# Patrones para detectar tipos de cartas
_RAMP_PATTERNS = re.compile(
    r"search your library for.{0,30}land|add \{|produce.*mana", re.IGNORECASE
)
_DRAW_PATTERNS = re.compile(r"draw \d+ card|draw a card", re.IGNORECASE)
_REMOVAL_PATTERNS = re.compile(
    r"destroy target|exile target|deals? \d+ damage to target", re.IGNORECASE
)


class DeckSuggester:
    """Suggests cards to improve a deck.

    Intenta primero búsqueda semántica via Vector Service usando el oracle text
    del comandante y las cartas más representativas del mazo. Si el Vector Service
    no está disponible, cae a heurísticas locales por color.
    """

    # Basic staples by color (usados como fallback)
    COLOR_STAPLES: dict[str, list[str]] = {
        "W": ["Swords to Plowshares", "Path to Exile", "Wrath of God", "Day of Judgment"],
        "U": ["Counterspell", "Mana Drain", "Brainstorm", "Ponder", "Force of Will"],
        "B": ["Thoughtseize", "Inquisition of Kozilek", "Fatal Push", "Dark Ritual"],
        "R": ["Lightning Bolt", "Chain Lightning", "Abrade", "Blood Moon"],
        "G": ["Birds of Paradise", "Llanowar Elves", "Nature's Claim", "Cultivate"],
        "C": ["Sol Ring", "Mana Crypt", "Arcane Signet"],  # Colorless staples
    }

    # Utility lands comúnmente jugadas
    UTILITY_LANDS: list[str] = [
        "Strip Mine", "Wasteland", "Ghost Quarter", "Field of Ruin",
        "Mutavault", "Blinkmoth Nexus", "Inkmoth Nexus",
        "Academy Ruins", "Buried Ruin", "Inventors' Fair",
    ]

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def suggest(
        self,
        deck_id: UUID,
        limit: int = 10,
        include_owned: bool = True,
        format_name: str | None = None,
    ) -> DeckSuggestions | None:
        """Generate card suggestions for a deck.

        Prioriza búsqueda semántica via Vector Service. Si no está disponible,
        usa heurísticas locales por color. En ambos casos, prioriza cartas que
        el usuario ya posee en su colección.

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

        # Obtener cartas baneadas del Rules Service (autoritativo), fallback local
        banned_cards: frozenset[str] = frozenset()
        if format_to_use:
            try:
                rules_client = RulesServiceClient()
                banned_cards = await rules_client.get_banned_cards("mtg", format_to_use)
            except Exception:
                banned_cards = rules.banned_cards if rules else frozenset()

        # Fetch composición del mazo (DeckCard → lista abstracta)
        items_stmt = (
            select(DeckCard, CatalogItem)
            .join(CatalogItem, DeckCard.catalog_item_id == CatalogItem.id)
            .where(DeckCard.deck_id == deck_id)
            .where(DeckCard.is_sideboard.is_(False))
        )
        result = await self._session.execute(items_stmt)
        deck_items = result.all()

        # Construir estado actual del mazo
        current_cards: set[str] = set()
        current_catalog_ids: set[str] = set()
        total_cards = 0
        color_identity: set[str] = set()

        for deck_card, catalog in deck_items:
            current_cards.add(catalog.canonical_name)
            current_catalog_ids.add(str(catalog.id))
            total_cards += deck_card.quantity
            colors = catalog.get_color_identity() if hasattr(catalog, "get_color_identity") else []
            color_identity.update(colors)

        # Buscar library_id del usuario para disponibilidad en colección
        lib_stmt = select(UserLibrary).where(
            UserLibrary.tenant_id == deck.tenant_id,
            UserLibrary.user_id == deck.user_id,
        )
        lib_result = await self._session.execute(lib_stmt)
        library = lib_result.scalar_one_or_none()
        library_id = library.id if library else None

        collection_availability: dict[str, dict] = {}
        if library_id:
            repo = LibraryRepository(self._session)
            collection_availability = await repo.get_collection_availability(
                library_id=library_id,
                exclude_deck_id=deck_id,
            )

        # --- Intentar búsqueda semántica ---
        try:
            all_suggestions = await self._semantic_suggest(
                deck=deck,
                deck_items=deck_items,
                current_cards=current_cards,
                current_catalog_ids=current_catalog_ids,
                color_identity=color_identity,
                collection_availability=collection_availability,
                banned_cards=banned_cards,
                format_to_use=format_to_use,
                limit=limit,
            )
        except VectorServiceError as e:
            logger.warning(f"Vector Service no disponible, usando heurísticas: {e}")
            all_suggestions = await self._heuristic_suggest(
                deck=deck,
                deck_items=deck_items,
                current_cards=current_cards,
                current_catalog_ids=current_catalog_ids,
                color_identity=color_identity,
                collection_availability=collection_availability,
                banned_cards=banned_cards,
                limit=limit,
            )

        # Aplicar disponibilidad de colección a todas las sugerencias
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

        # Deduplicar y ordenar por disponibilidad + relevancia
        def sort_key(s: SuggestedCard) -> tuple[int, float]:
            if s.available_count > 0:
                priority = 0  # Disponible — mayor prioridad
            elif s.other_decks:
                priority = 1  # En otros mazos
            elif s.in_collection:
                priority = 2  # En colección pero todas usadas
            else:
                priority = 3  # No en colección
            return (priority, -s.relevance_score)

        seen_names: set[str] = set()
        unique_suggestions = []
        for s in sorted(all_suggestions, key=sort_key):
            if s.card_name not in seen_names and s.card_name not in current_cards:
                seen_names.add(s.card_name)
                unique_suggestions.append(s)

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

    # =========================================================================
    # Búsqueda semántica
    # =========================================================================

    async def _semantic_suggest(
        self,
        deck: Deck,
        deck_items: Sequence[Any],
        current_cards: set[str],
        current_catalog_ids: set[str],
        color_identity: set[str],
        collection_availability: dict[str, dict],
        banned_cards: frozenset[str],
        format_to_use: str | None,
        limit: int,
    ) -> list[SuggestedCard]:
        """Sugerencias usando búsqueda semántica via Vector Service.

        Raises:
            VectorServiceError: Si el Vector Service no está disponible.
        """
        queries = await self._build_queries(deck, deck_items)

        if not queries:
            # Sin commander ni cartas — no hay base para búsqueda semántica
            raise VectorServiceError("No hay queries semánticas disponibles para este mazo")

        colors_list = list(color_identity) if color_identity else None
        candidates = await self._aggregate_semantic(
            queries=queries,
            colors=colors_list,
            legal_in=format_to_use,
        )

        # Filtrar cartas ya en el mazo y baneadas
        candidates = [
            c for c in candidates
            if c.catalog_id not in current_catalog_ids
            and c.card_name not in banned_cards
        ]

        # Convertir a SuggestedCard
        semantic_suggestions = [
            SuggestedCard(
                card_name=c.card_name,
                catalog_item_id=c.catalog_id,
                reason=f"Sugerencia semántica (similitud {c.score:.0%})",
                relevance_score=c.score,
                category=SuggestionCategory.UTILITY,
                type_line=c.type_line,
                mana_cost=c.mana_cost,
                image_uri=c.image_uri,
            )
            for c in candidates[:limit]
        ]

        # Si el semántico no llena el límite, completar con colección propia
        if len(semantic_suggestions) < limit:
            collection_suggestions = await self._suggest_from_collection(
                collection_availability=collection_availability,
                current_cards=current_cards,
                current_catalog_ids=current_catalog_ids
                | {s.catalog_item_id for s in semantic_suggestions},
                color_identity=color_identity,
                limit=limit - len(semantic_suggestions),
                banned_cards=banned_cards,
                game_id=deck.game_id,
            )
            semantic_suggestions.extend(collection_suggestions)

        return semantic_suggestions

    async def _build_queries(
        self,
        deck: Deck,
        deck_items: Sequence[Any],
    ) -> list[str]:
        """Construir hasta 3 queries semánticas para el mazo.

        Query A: oracle_text del comandante (limpio).
        Query B: oracle_texts de las 3 cartas más frecuentes (excl. tierras y comandante).
        Query C: descripción del gap detectado (ramp, draw, removal).

        Returns:
            Lista de strings para buscar en el Vector Service.
        """
        queries: list[str] = []

        # Query A — oracle text del comandante
        if isinstance(deck.commander_id, UUID):
            commander_stmt = select(CatalogItem).where(CatalogItem.id == deck.commander_id)
            result = await self._session.execute(commander_stmt)
            commander = result.scalar_one_or_none()
            if commander and commander.oracle_text:
                clean = self._clean_oracle_text(commander.oracle_text)
                if clean:
                    queries.append(clean)

        # Query B — oracle text de cartas archetype (top 3 por quantity, excluyendo tierras)
        archetype_texts: list[str] = []
        commander_catalog_id = str(deck.commander_id) if deck.commander_id else None

        # Ordenar por quantity descendente, excluir tierras y el comandante
        sorted_items = sorted(
            deck_items,
            key=lambda row: row[0].quantity,
            reverse=True,
        )
        for deck_card, catalog in sorted_items:
            if len(archetype_texts) >= 3:
                break
            if "Land" in (catalog.type_line or ""):
                continue
            if commander_catalog_id and str(catalog.id) == commander_catalog_id:
                continue
            if catalog.oracle_text:
                clean = self._clean_oracle_text(catalog.oracle_text)
                if clean:
                    archetype_texts.append(clean)

        if archetype_texts:
            queries.append(" ".join(archetype_texts[:3]))

        # Query C — gap del mazo
        gap_query = self._build_gap_query(deck_items)
        if gap_query:
            queries.append(gap_query)

        return queries

    def _build_gap_query(self, deck_items: Sequence[Any]) -> str | None:
        """Detectar gaps en el mazo y retornar una query descriptiva."""
        ramp_count = 0
        draw_count = 0
        removal_count = 0

        for deck_card, catalog in deck_items:
            if "Land" in (catalog.type_line or ""):
                continue
            oracle = catalog.oracle_text if isinstance(catalog.oracle_text, str) else ""
            qty = deck_card.quantity
            if _RAMP_PATTERNS.search(oracle):
                ramp_count += qty
            if _DRAW_PATTERNS.search(oracle):
                draw_count += qty
            if _REMOVAL_PATTERNS.search(oracle):
                removal_count += qty

        gaps: list[str] = []
        if ramp_count < _RAMP_THRESHOLD:
            gaps.append("mana ramp accelerate search library land")
        if draw_count < _DRAW_THRESHOLD:
            gaps.append("card draw advantage refill hand")
        if removal_count < _REMOVAL_THRESHOLD:
            gaps.append("destroy exile target creature removal")

        return " | ".join(gaps) if gaps else None

    async def _aggregate_semantic(
        self,
        queries: list[str],
        colors: list[str] | None,
        legal_in: str | None,
    ) -> list[_SemanticCandidate]:
        """Llamar al Vector Service para cada query y agregar resultados.

        Cartas que aparecen en múltiples queries reciben +0.05 por aparición extra.

        Raises:
            VectorServiceError: Si el Vector Service no está disponible.
        """
        vector_client = VectorServiceClient()
        try:
            aggregated: dict[str, _SemanticCandidate] = {}

            for query in queries:
                results = await vector_client.search(
                    query=query,
                    colors=colors,
                    color_mode="subset",
                    legal_in=legal_in,
                    limit=30,
                    min_similarity=0.72,
                )
                for item in results:
                    catalog_id = str(item.get("id", ""))
                    if not catalog_id:
                        continue

                    similarity = float(item.get("similarity", 0.0))

                    if catalog_id in aggregated:
                        existing = aggregated[catalog_id]
                        # Bonus por aparecer en múltiples queries
                        existing.score = min(1.0, (existing.score + similarity) / 2 + 0.05)
                        existing.appearances += 1
                    else:
                        aggregated[catalog_id] = _SemanticCandidate(
                            catalog_id=catalog_id,
                            card_name=str(item.get("canonical_name", "")),
                            mana_cost=item.get("mana_cost"),
                            type_line=item.get("type_line"),
                            image_uri=item.get("image_uri"),
                            score=similarity,
                        )

            # Ordenar por score descendente
            return sorted(aggregated.values(), key=lambda c: c.score, reverse=True)
        finally:
            await vector_client.close()

    @staticmethod
    def _clean_oracle_text(text: Any) -> str:
        """Limpiar oracle text para usar como query semántica.

        Elimina reminder text entre paréntesis y trunca a 200 caracteres.
        """
        if not isinstance(text, str):
            return ""
        # Eliminar reminder text en paréntesis
        cleaned = re.sub(r"\([^)]*\)", "", text)
        # Colapsar whitespace
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        # Truncar
        return cleaned[:200]

    # =========================================================================
    # Heurísticas (fallback)
    # =========================================================================

    async def _heuristic_suggest(
        self,
        deck: Deck,
        deck_items: Sequence[Any],
        current_cards: set[str],
        current_catalog_ids: set[str],
        color_identity: set[str],
        collection_availability: dict[str, dict],
        banned_cards: frozenset[str],
        limit: int,
    ) -> list[SuggestedCard]:
        """Sugerencias basadas en heurísticas locales por color (fallback)."""
        all_suggestions: list[SuggestedCard] = []

        # 1. Desde la colección del usuario (prioridad)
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

        # 2. Staples por color no presentes en el mazo
        staple_suggestions = await self._suggest_color_staples(
            color_identity, current_cards, limit // 3, banned_cards, game_id=deck.game_id
        )
        all_suggestions.extend(staple_suggestions)

        # 3. Utility lands
        if len(current_cards) > 0:
            land_suggestions = await self._suggest_utility_lands(
                current_cards, 2, banned_cards, game_id=deck.game_id
            )
            all_suggestions.extend(land_suggestions)

        # 4. Fill gaps por composición
        gap_suggestions = await self._suggest_fill_gaps(
            deck_items, current_cards, color_identity, limit // 4, deck.game_id
        )
        all_suggestions.extend(gap_suggestions)

        return all_suggestions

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
        """Sugerir cartas desde la colección del usuario."""
        suggestions: list[SuggestedCard] = []

        available_ids = [
            cat_id for cat_id, avail in collection_availability.items()
            if avail.get("available", 0) > 0 and cat_id not in current_catalog_ids
        ]

        if not available_ids:
            return suggestions

        uuids = [UUID(cat_id) for cat_id in available_ids]
        stmt = select(CatalogItem).where(CatalogItem.id.in_(uuids))
        if game_id is not None:
            stmt = stmt.where(CatalogItem.game_id == game_id)
        result = await self._session.execute(stmt)
        catalog_items = result.scalars().all()

        for catalog in catalog_items:
            if catalog.canonical_name in current_cards:
                continue
            if catalog.canonical_name in banned_cards:
                continue

            card_colors = catalog.get_color_identity() if hasattr(catalog, "get_color_identity") else []
            if card_colors and not all(c in color_identity for c in card_colors):
                continue

            avail = collection_availability.get(str(catalog.id), {})
            available_count = avail.get("available", 0)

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
                other_decks=[],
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
        """Suggest color staples not currently in deck."""
        suggestions: list[SuggestedCard] = []

        relevant_staples: list[str] = []
        for color in color_identity:
            if color in self.COLOR_STAPLES:
                relevant_staples.extend(self.COLOR_STAPLES[color])
        relevant_staples.extend(self.COLOR_STAPLES.get("C", []))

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
                if catalog.canonical_name in current_cards:
                    continue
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
        """Suggest utility lands."""
        suggestions: list[SuggestedCard] = []

        stmt = select(CatalogItem).where(
            CatalogItem.canonical_name.in_(self.UTILITY_LANDS)
        )
        if game_id is not None:
            stmt = stmt.where(CatalogItem.game_id == game_id)
        stmt = stmt.distinct(CatalogItem.canonical_name)
        result = await self._session.execute(stmt)
        catalog_items = result.scalars().all()

        for catalog in catalog_items:
            if catalog.canonical_name in current_cards:
                continue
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
        """Suggest cards to fill gaps in deck composition."""
        suggestions: list[SuggestedCard] = []

        type_counts: dict[str, int] = {}
        for item, catalog in deck_items:
            type_line = catalog.type_line or ""
            quantity = item.quantity
            for t in ["Creature", "Instant", "Sorcery", "Artifact", "Enchantment", "Land"]:
                if t in type_line:
                    type_counts[t] = type_counts.get(t, 0) + quantity
                    break

        creature_count = type_counts.get("Creature", 0)

        if creature_count < 15:
            stmt = (
                select(CatalogItem)
                .where(CatalogItem.type_line.ilike("%Creature%"))
                .where(CatalogItem.cmc <= 3)
            )
            if game_id is not None:
                stmt = stmt.where(CatalogItem.game_id == game_id)
            stmt = stmt.limit(10)
            result = await self._session.execute(stmt)
            creatures = result.scalars().all()

            for catalog in creatures:
                if catalog.canonical_name not in current_cards:
                    card_colors = catalog.get_color_identity() if hasattr(catalog, "get_color_identity") else []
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
        """Get format name from format UUID."""
        if format_id is None:
            return None

        stmt = select(GameFormat).where(GameFormat.id == format_id)
        result = await self._session.execute(stmt)
        game_format = result.scalar_one_or_none()

        return game_format.name if game_format else None


__all__ = ["DeckSuggester", "DeckSuggestions", "SuggestedCard", "SuggestionCategory", "DeckReference"]
