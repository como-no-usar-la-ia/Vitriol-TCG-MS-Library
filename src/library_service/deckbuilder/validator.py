"""Deck Validator - Validates decks against format rules."""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mtcg_common.db.catalog import CatalogItem, GameFormat
from library_service.db.models import Deck, LibraryItem
from library_service.deckbuilder.format_rules import (
    FormatRules,
    get_format_rules,
    is_basic_land,
)
from library_service.deckbuilder.stats import build_stats_dict
from library_service.services.rules_client import RulesServiceClient, RulesServiceError

from library_service.config import get_settings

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
    """Validates a deck against format-specific rules.

    Uses Rules Service for validation when available, falls back to
    local format_rules.py if the service is unreachable.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize validator.

        Args:
            session: Database session
        """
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
        """Validate a deck against format rules.

        Attempts to use Rules Service first, falls back to local validation
        if the service is unavailable.

        Args:
            deck_id: Deck UUID
            format_name: Format to validate against (uses deck's format if None)

        Returns:
            ValidationResult with is_valid, issues, and stats
        """
        # Fetch deck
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

        # Determine format to use
        format_to_use = format_name or await self._get_format_name_from_id(deck.format_id)
        if not format_to_use:
            return ValidationResult(
                is_valid=False,
                format_name="unknown",
                issues=[ValidationIssue(
                    severity="error",
                    code="UNKNOWN_FORMAT",
                    message="No format specified and deck has no format",
                )],
            )

        # Fetch deck items with catalog data
        items_stmt = (
            select(LibraryItem, CatalogItem)
            .join(CatalogItem, LibraryItem.catalog_item_id == CatalogItem.id)
            .where(LibraryItem.deck_id == deck_id)
        )
        result = await self._session.execute(items_stmt)
        deck_items = result.all()

        # Build card data structure
        cards: dict[str, dict] = {}  # canonical_name -> {quantity, card_info}
        total_cards = 0
        commander_name: str | None = None
        commander_catalog: CatalogItem | None = None

        for item, catalog in deck_items:
            name = catalog.canonical_name
            if name not in cards:
                cards[name] = {
                    "quantity": 0,
                    "catalog": catalog,
                    "item_ids": [],
                }
            cards[name]["quantity"] += item.quantity
            cards[name]["item_ids"].append(item.id)
            total_cards += item.quantity

            # Check for commander
            if deck.commander_id and catalog.id == deck.commander_id:
                commander_name = name
                commander_catalog = catalog

        # Try Rules Service first
        try:
            return await self._validate_via_rules_service(
                format_to_use=format_to_use,
                cards=cards,
                total_cards=total_cards,
                commander_name=commander_name,
                commander_catalog=commander_catalog,
            )
        except RulesServiceError as e:
            logger.warning(
                f"Rules service unavailable for format '{format_to_use}', "
                f"falling back to local validation: {e}"
            )
            # Fall back to local validation
            return await self._validate_locally(
                format_to_use=format_to_use,
                cards=cards,
                total_cards=total_cards,
                commander_name=commander_name,
                commander_catalog=commander_catalog,
                deck=deck,
            )

        finally:
            await self._get_rules_client().close()

    async def _validate_via_rules_service(
        self,
        format_to_use: str,
        cards: dict[str, dict],
        total_cards: int,
        commander_name: str | None,
        commander_catalog: CatalogItem | None,
    ) -> ValidationResult:
        """Validate deck using Rules Service.

        Args:
            format_to_use: Format name (e.g., "commander")
            cards: Dict of card name -> {quantity, catalog, item_ids}
            total_cards: Total number of cards in deck
            commander_name: Name of commander if present
            commander_catalog: CatalogItem of commander if present

        Returns:
            ValidationResult from Rules Service
        Raises:
            RulesServiceError: If the service is unavailable
        """
        client = self._get_rules_client()

        # Prepare cards for Rule Service
        cards_for_rules = []
        for name, data in cards.items():
            catalog = data["catalog"]
            cards_for_rules.append({
                "canonical_name": name,
                "quantity": data["quantity"],
                "is_commander": commander_catalog is not None and catalog.id == commander_catalog.id,
                "color_identity": catalog.get_color_identity() if hasattr(catalog, 'get_color_identity') else [],
                "type_line": catalog.type_line or "",
            })

        try:
            response = await client.validate_deck(
                game_code="mtg",
                format_code=format_to_use.lower(),
                cards=cards_for_rules,
                commander_name=commander_name,
            )

            # Map Rules Service response to ValidationResult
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
        finally:
            await client.close()

    async def _validate_locally(
        self,
        format_to_use: str,
        cards: dict[str, dict],
        total_cards: int,
        commander_name: str | None,
        commander_catalog: CatalogItem | None,
        deck: Deck,
    ) -> ValidationResult:
        """Validate deck using local format_rules.py (fallback).

        This is used when Rules Service is unavailable.

        Args:
            format_to_use: Format name (e.g., "commander")
            cards: Dict of card name -> {quantity, catalog, item_ids}
            total_cards: Total number of cards in deck
            commander_name: Name of commander if present
            commander_catalog: CatalogItem of commander if present
            deck: Deck model instance

        Returns:
            ValidationResult from local validation
        """
        rules = get_format_rules(format_to_use)
        if rules is None:
            return ValidationResult(
                is_valid=False,
                format_name=format_to_use,
                issues=[ValidationIssue(
                    severity="error",
                    code="UNKNOWN_FORMAT",
                    message=f"Unknown format: {format_to_use}",
                )],
            )

        issues: list[ValidationIssue] = []

        # Add warning about fallback
        issues.append(ValidationIssue(
            severity="warning",
            code="RULES_SERVICE_FALLBACK",
            message="Using local validation (Rules Service unavailable)",
            details={},
        ))

        # 1. Check deck size
        size_issue = self._validate_deck_size(total_cards, rules)
        if size_issue:
            issues.append(size_issue)

        # 2. Check card copies
        copy_issues = self._validate_card_copies(cards, rules)
        issues.extend(copy_issues)

        # 3. Check banned cards
        banned_issues = self._validate_banned_cards(cards, rules)
        issues.extend(banned_issues)

        # 4. Check restricted cards (Vintage)
        restricted_issues = self._validate_restricted_cards(cards, rules)
        issues.extend(restricted_issues)

        # 5. Check commander requirements
        commander_issues = self._validate_commander(
            commander_name, deck.commander_id, rules, commander_catalog
        )
        issues.extend(commander_issues)

        # 6. Check color identity (Commander format)
        color_identity_issues = self._validate_color_identity(cards, commander_catalog, rules)
        issues.extend(color_identity_issues)

        # Build stats
        stats = build_stats_dict(cards, total_cards, commander_name)

        # Determine validity (any error-level issues = invalid, except fallback warning)
        has_errors = any(
            i.severity == "error" for i in issues
        )

        return ValidationResult(
            is_valid=not has_errors,
            format_name=rules.format_name,
            issues=issues,
            stats=stats,
            total_cards=total_cards,
            unique_cards=len(cards),
            commander=commander_name,
        )
    def _validate_deck_size(self, total_cards: int, rules: FormatRules) -> ValidationIssue | None:
        """Validate deck size against format rules."""
        if total_cards < rules.min_main_deck:
            return ValidationIssue(
                severity="error",
                code="DECK_TOO_SMALL",
                message=f"Deck has {total_cards} cards, minimum is {rules.min_main_deck}",
                details={
                    "actual": total_cards,
                    "required": rules.min_main_deck,
                },
            )
        if rules.max_main_deck and total_cards > rules.max_main_deck:
            return ValidationIssue(
                severity="error",
                code="DECK_TOO_LARGE",
                message=f"Deck has {total_cards} cards, maximum is {rules.max_main_deck}",
                details={
                    "actual": total_cards,
                    "maximum": rules.max_main_deck,
                },
            )
        return None
    def _validate_card_copies(
        self,
        cards: dict[str, dict],
        rules: FormatRules,
    ) -> list[ValidationIssue]:
        """Validate card copy counts."""
        issues: list[ValidationIssue] = []

        for name, data in cards.items():
            quantity = data["quantity"]

            # Basic lands are exempt from copy limits
            if is_basic_land(name):
                continue

            if quantity > rules.max_copies:
                issues.append(ValidationIssue(
                    severity="error",
                    code="TOO_MANY_COPIES",
                    message=f"'{name}' has {quantity} copies, maximum is {rules.max_copies}",
                    details={
                        "card_name": name,
                        "actual": quantity,
                        "maximum": rules.max_copies,
                    },
                ))
        return issues
    def _validate_banned_cards(
        self,
        cards: dict[str, dict],
        rules: FormatRules,
    ) -> list[ValidationIssue]:
        """Check for banned card."""
        issues: list[ValidationIssue] = []

        for name in cards:
            if name in rules.banned_cards:
                issues.append(ValidationIssue(
                    severity="error",
                    code="BANNED_CARD",
                    message=f"'{name}' is banned in {rules.format_name}",
                    details={
                        "card_name": name,
                        "format": rules.format_name,
                    },
                ))
        return issues
    def _validate_restricted_cards(
        self,
        cards: dict[str, dict],
        rules: FormatRules,
    ) -> list[ValidationIssue]:
        """Check for restricted cards (max 1 copy)."""
        issues: list[ValidationIssue] = []

        for name, data in cards.items():
            if name in rules.restricted_cards and data["quantity"] > 1:
                issues.append(ValidationIssue(
                    severity="error",
                    code="RESTRICTED_CARD",
                    message=f"'{name}' is restricted to 1 copy in {rules.format_name}",
                    details={
                        "card_name": name,
                        "actual": data["quantity"],
                        "maximum": 1,
                    },
                ))
        return issues
    def _validate_commander(
        self,
        commander_name: str | None,
        commander_id: UUID | None,
        rules: FormatRules,
        commander_catalog: CatalogItem | None = None,
    ) -> list[ValidationIssue]:
        """Validate commander requirements.

        Args:
            commander_name: Name of the commander
            commander_id: UUID of the commander card
            rules: Format rules
            commander_catalog: Catalog item for the commander (for type validation)
        """
        issues: list[ValidationIssue] = []

        if rules.requires_commander and not commander_id:
            issues.append(ValidationIssue(
                severity="error",
                code="MISSING_COMMANDER",
                message=f"{rules.format_name} requires a commander",
                details={},
            ))
            return issues

        # Validate that commander is a Legendary Creature
        if commander_catalog:
            type_line = commander_catalog.type_line or ""
            is_legendary = "Legendary" in type_line
            is_creature = "Creature" in type_line

            if not is_legendary or not is_creature:
                issues.append(ValidationIssue(
                    severity="error",
                    code="INVALID_COMMANDER",
                    message=f"'{commander_name}' is not a Legendary creature",
                    details={"type_line": type_line},
                ))
        return issues
    def _validate_color_identity(
        self,
        cards: dict[str, dict],
        commander_catalog: CatalogItem | None,
        rules: FormatRules,
    ) -> list[ValidationIssue]:
        """Validate that all cards are within commander's color identity.

        In Commander format, each card's color identity must to be a subset
        of the commander's color identity.

        Args:
            cards: Dict of card name -> {quantity, catalog, item_ids}
            commander_catalog: Catalog item for the commander
            rules: Format rules
        Returns:
            List of validation issues for cards outside color identity
        """
        issues: list[ValidationIssue] = []

        # Only validate for formats that require commander (Commander, Brawl, etc.)
        if not rules.requires_commander:
            return issues
        if commander_catalog is None:
            return issues
        # Get commander's color identity
        commander_identity = set(
            commander_catalog.get_color_identity()
            if hasattr(commander_catalog, 'get_color_identity')
            else []
        )

        # Check each card's color identity
        for name, data in cards.items():
            catalog = data["catalog"]

            # Skip the commander itself
            if catalog.id == commander_catalog.id:
                continue

            # Get card's color identity
            card_identity = set(
                catalog.get_color_identity()
                if hasattr(catalog, 'get_color_identity')
                else []
            )

            # Check if card's identity is a subset of commander's identity
            # Empty identity (colorless) is always allowed
            if card_identity and not card_identity.issubset(commander_identity):
                # Card has colors outside commander's identity
                outside_colors = card_identity - commander_identity
                issues.append(ValidationIssue(
                    severity="error",
                    code="COLOR_IDENTITY_VIOLATION",
                    message=f"'{name}' has color identity {self._format_colors(card_identity)} "
                            f"which is not allowed in commander with identity "
                            f"{self._format_colors(commander_identity)}",
                    details={
                        "card_name": name,
                        "card_identity": sorted(card_identity),
                        "commander_identity": sorted(commander_identity),
                        "outside_colors": sorted(outside_colors),
                    },
                ))
        return issues
    def _format_colors(self, colors: set[str]) -> str:
        """Format a set of colors for display in WUBRG order."""
        wubrg = ["W", "U", "B", "R", "G"]
        sorted_colors = [c for c in wubrg if c in colors]
        if not sorted_colors:
            return "colorless"
        return "{" + "}{".join(sorted_colors) + "}"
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


__all__ = ["DeckValidator", "ValidationResult", "ValidationIssue"]
