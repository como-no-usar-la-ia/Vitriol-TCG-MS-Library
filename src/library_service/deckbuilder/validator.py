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
    """Validates a deck against format-specific rules."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize validator.

        Args:
            session: Database session
        """
        self._session = session

    async def validate(
        self,
        deck_id: UUID,
        format_name: str | None = None,
    ) -> ValidationResult:
        """Validate a deck against format rules.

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

        # Get format rules
        format_to_use = format_name or await self._get_format_name_from_id(deck.format_id)
        rules = get_format_rules(format_to_use) if format_to_use else None

        if rules is None:
            return ValidationResult(
                is_valid=False,
                format_name=format_to_use or "unknown",
                issues=[ValidationIssue(
                    severity="error",
                    code="UNKNOWN_FORMAT",
                    message=f"Unknown format: {format_to_use}",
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

        # Start validation
        issues: list[ValidationIssue] = []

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
        commander_issues = self._validate_commander(commander_name, deck.commander_id, rules)
        issues.extend(commander_issues)

        # Build stats
        stats = self._build_stats(cards, total_cards, commander_name)

        # Determine validity (any error-level issues = invalid)
        has_errors = any(i.severity == "error" for i in issues)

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
        """Check for banned cards."""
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
    ) -> list[ValidationIssue]:
        """Validate commander requirements."""
        issues: list[ValidationIssue] = []

        if rules.requires_commander and not commander_id:
            issues.append(ValidationIssue(
                severity="error",
                code="MISSING_COMMANDER",
                message=f"{rules.format_name} requires a commander",
                details={},
            ))

        return issues

    def _build_stats(
        self,
        cards: dict[str, dict],
        total_cards: int,
        commander_name: str | None,
    ) -> dict:
        """Build deck statistics."""
        # Count colors
        color_counts: dict[str, int] = {"W": 0, "U": 0, "B": 0, "R": 0, "G": 0, "C": 0}

        # Count types
        type_counts: dict[str, int] = {}

        # Mana curve (CMC distribution)
        cmc_counts: dict[int, int] = {}

        for name, data in cards.items():
            catalog = data["catalog"]
            quantity = data["quantity"]

            # Colors - use get_colors() method from CatalogItem
            colors = catalog.get_colors() if hasattr(catalog, 'get_colors') else (catalog.colors or [])
            for color in colors:
                if color in color_counts:
                    color_counts[color] += quantity

            # Types
            type_line = catalog.type_line or ""
            main_type = type_line.split("—")[0].strip() if "—" in type_line else type_line
            # Extract primary type
            primary_types = ["Creature", "Instant", "Sorcery", "Artifact", "Enchantment", "Planeswalker", "Land"]
            for pt in primary_types:
                if pt in type_line:
                    type_counts[pt] = type_counts.get(pt, 0) + quantity
                    break

            # CMC
            cmc = float(catalog.cmc or 0)
            cmc_int = int(cmc)
            cmc_counts[cmc_int] = cmc_counts.get(cmc_int, 0) + quantity

        return {
            "total_cards": total_cards,
            "unique_cards": len(cards),
            "color_distribution": color_counts,
            "type_distribution": type_counts,
            "mana_curve": cmc_counts,
            "commander": commander_name,
        }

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
