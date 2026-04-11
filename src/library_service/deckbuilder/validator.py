"""Deck Validator - Valida mazos contra reglas de formato via Rules Service.

No contiene lógica específica de ningún juego. Toda la validación
se delega al Rules Service, que lee reglas desde la base de datos.
"""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from mtcg_common.db.catalog import CatalogItem, Game, GameFormat
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.db.models import Deck, DeckCard
from library_service.services.rules_client import RulesServiceClient, RulesServiceError

logger = logging.getLogger(__name__)


@dataclass
class ValidationIssue:
    """A single validation issue."""

    severity: str  # "error", "warning", "info"
    code: str
    message: str
    details: dict = field(default_factory=dict)


@dataclass
class ValidationResult:
    """Result of deck validation."""

    is_valid: bool
    format_name: str
    issues: list[ValidationIssue] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    # Deck stats
    total_cards: int = 0
    unique_cards: int = 0
    commander: str | None = None


class DeckValidator:
    """Valida un mazo contra reglas de formato via Rules Service.

    No contiene lógica específica de ningún juego. Toda validación
    se delega al Rules Service, que lee reglas desde la base de datos
    de forma data-driven (constraints, banned lists, etc.).
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._rules_client: RulesServiceClient | None = None

    def _get_rules_client(self) -> RulesServiceClient:
        """Get or create Rules Service client (lazy init)."""
        if self._rules_client is None:
            self._rules_client = RulesServiceClient()
        return self._rules_client

    async def validate(
        self,
        deck_id: UUID,
        format_name: str | None = None,
    ) -> ValidationResult:
        """Validate a deck against format rules via Rules Service.

        Args:
            deck_id: Deck UUID
            format_name: Format to validate against (uses deck's format if None)

        Returns:
            ValidationResult with is_valid, issues, and stats
        """
        deck = await self._session.get(Deck, deck_id)
        if deck is None:
            return ValidationResult(
                is_valid=False,
                format_name=format_name or "unknown",
                issues=[ValidationIssue(
                    severity="error",
                    code="DECK_NOT_FOUND",
                    message=f"Deck {deck_id} not found",
                )],
            )

        # Obtener format_code y game_code desde la DB
        format_info = await self._get_format_info_from_id(deck.format_id)
        if format_info is None:
            return ValidationResult(
                is_valid=False,
                format_name=format_name or "unknown",
                issues=[ValidationIssue(
                    severity="error",
                    code="UNKNOWN_FORMAT",
                    message=(
                        "Deck has no format assigned. Set a format before validating."
                        if format_name
                        else "No format specified and deck has no format"
                    ),
                )],
            )

        format_code, game_code = format_info
        format_to_use = format_name or format_code

        # Fetch composición del mazo
        items_stmt = (
            select(DeckCard, CatalogItem)
            .join(CatalogItem, DeckCard.catalog_item_id == CatalogItem.id)
            .where(DeckCard.deck_id == deck_id)
            .where(DeckCard.is_sideboard.is_(False))
        )
        result = await self._session.execute(items_stmt)
        deck_items = result.all()

        # Build card data structure
        cards: dict[str, dict] = {}
        total_cards = 0
        commander_name: str | None = None
        commander_catalog: CatalogItem | None = None

        for deck_card, catalog in deck_items:
            name = catalog.canonical_name
            if name not in cards:
                cards[name] = {"quantity": 0, "catalog": catalog}
            cards[name]["quantity"] += deck_card.quantity
            total_cards += deck_card.quantity

            if deck.commander_id and catalog.id == deck.commander_id:
                commander_name = name
                commander_catalog = catalog

        # Delegar al Rules Service
        try:
            return await self._validate_via_rules_service(
                format_to_use=format_to_use,
                game_code=game_code,
                cards=cards,
                total_cards=total_cards,
                commander_name=commander_name,
                commander_catalog=commander_catalog,
            )
        except RulesServiceError as e:
            logger.error(f"Rules service unavailable para formato '{format_to_use}': {e}")
            return ValidationResult(
                is_valid=False,
                format_name=format_to_use,
                issues=[ValidationIssue(
                    severity="error",
                    code="RULES_SERVICE_UNAVAILABLE",
                    message="Cannot validate deck: Rules Service is unavailable",
                    details={"format": format_to_use, "game": game_code},
                )],
                total_cards=total_cards,
                unique_cards=len(cards),
                commander=commander_name,
            )
        finally:
            if self._rules_client is not None:
                await self._rules_client.close()

    async def _validate_via_rules_service(
        self,
        format_to_use: str,
        game_code: str,
        cards: dict[str, dict],
        total_cards: int,
        commander_name: str | None,
        commander_catalog: CatalogItem | None,
    ) -> ValidationResult:
        """Delegar validación completa al Rules Service."""
        client = self._get_rules_client()

        cards_for_rules = []
        for name, data in cards.items():
            catalog = data["catalog"]
            card_dict = {
                "canonical_name": name,
                "quantity": data["quantity"],
                "is_commander": (
                    commander_catalog is not None
                    and catalog.id == commander_catalog.id
                ),
                "color_identity": (
                    catalog.get_color_identity()
                    if hasattr(catalog, "get_color_identity")
                    else []
                ),
                "type_line": catalog.type_line or "",
            }
            # Campos opcionales para validación avanzada (Lairen, etc.)
            if catalog.rarity:
                card_dict["rarity"] = catalog.rarity
            attrs = catalog.attributes or {}
            if attrs.get("subtypes"):
                card_dict["subtypes"] = attrs["subtypes"]
            if attrs.get("supertype"):
                card_dict["supertype"] = attrs["supertype"]
            cards_for_rules.append(card_dict)

        response = await client.validate_deck(
            game_code=game_code,
            format_code=format_to_use.lower(),
            cards=cards_for_rules,
            commander_name=commander_name,
        )

        # Mapear respuesta del Rules Service a ValidationResult
        issues = []
        for err in response.get("errors", []):
            issues.append(ValidationIssue(
                severity=err.get("severity", "error"),
                code=err.get("code", "UNKNOWN"),
                message=err.get("message", ""),
                details=err.get("details", {}),
            ))
        for warn in response.get("warnings", []):
            issues.append(ValidationIssue(
                severity=warn.get("severity", "warning"),
                code=warn.get("code", "UNKNOWN"),
                message=warn.get("message", ""),
                details=warn.get("details", {}),
            ))

        stats = response.get("stats", {})
        return ValidationResult(
            is_valid=response.get("valid", False),
            format_name=response.get("format", format_to_use),
            issues=issues,
            stats=stats,
            total_cards=stats.get("total_cards", total_cards),
            unique_cards=stats.get("unique_cards", len(cards)),
            commander=stats.get("commander", commander_name),
        )

    async def _get_format_info_from_id(
        self, format_id: UUID | None
    ) -> tuple[str | None, str | None] | None:
        """Get format code and game code from format UUID."""
        if format_id is None:
            return None

        stmt = (
            select(GameFormat.code, Game.code)
            .join(Game, GameFormat.game_id == Game.id)
            .where(GameFormat.id == format_id)
        )
        result = await self._session.execute(stmt)
        row = result.one_or_none()
        if row is None:
            return None
        return (row[0], row[1])


__all__ = ["DeckValidator", "ValidationResult", "ValidationIssue"]
