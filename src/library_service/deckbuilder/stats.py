"""Shared deck statistics calculation functions.

This module provides common statistics calculations used by both
the validator and analyzer to avoid code duplication.
"""

from typing import Any


def calculate_color_counts(cards: dict[str, dict]) -> dict[str, int]:
    """Calculate color counts from a cards dict.

    Args:
        cards: Dict of card_name -> {quantity, catalog, ...}

    Returns:
        Dict of color -> count (W, U, B, R, G, C)
    """
    color_counts: dict[str, int] = {"W": 0, "U": 0, "B": 0, "R": 0, "G": 0, "C": 0}

    for data in cards.values():
        catalog = data["catalog"]
        quantity = data["quantity"]

        # Use get_colors() method from CatalogItem
        colors = catalog.get_colors() if hasattr(catalog, 'get_colors') else (catalog.colors or [])
        if not colors:
            # Colorless
            color_counts["C"] += quantity
        else:
            for color in colors:
                if color in color_counts:
                    color_counts[color] += quantity

    return color_counts


def calculate_type_counts(cards: dict[str, dict]) -> dict[str, int]:
    """Calculate card type counts from a cards dict.

    Args:
        cards: Dict of card_name -> {quantity, catalog, ...}

    Returns:
        Dict of type_name -> count
    """
    type_counts: dict[str, int] = {}
    primary_types = [
        "Creature", "Instant", "Sorcery",
        "Artifact", "Enchantment", "Planeswalker", "Land"
    ]

    for data in cards.values():
        catalog = data["catalog"]
        quantity = data["quantity"]
        type_line = catalog.type_line or ""

        for pt in primary_types:
            if pt in type_line:
                type_counts[pt] = type_counts.get(pt, 0) + quantity
                break

    return type_counts


def calculate_cmc_counts(cards: dict[str, dict]) -> dict[int, int]:
    """Calculate CMC distribution from a cards dict.

    Args:
        cards: Dict of card_name -> {quantity, catalog, ...}

    Returns:
        Dict of cmc -> count
    """
    cmc_counts: dict[int, int] = {}

    for data in cards.values():
        catalog = data["catalog"]
        quantity = data["quantity"]

        cmc = float(catalog.cmc or 0)
        cmc_int = int(cmc)
        cmc_counts[cmc_int] = cmc_counts.get(cmc_int, 0) + quantity

    return cmc_counts


def build_stats_dict(
    cards: dict[str, dict],
    total_cards: int,
    commander_name: str | None = None,
) -> dict[str, Any]:
    """Build complete stats dict from cards data.

    This is the main entry point for building statistics that
    both validator and analyzer can use.

    Args:
        cards: Dict of card_name -> {quantity, catalog, ...}
        total_cards: Total number of cards in deck
        commander_name: Optional commander name

    Returns:
        Dict with color_distribution, type_distribution, mana_curve, etc.
    """
    return {
        "total_cards": total_cards,
        "unique_cards": len(cards),
        "color_distribution": calculate_color_counts(cards),
        "type_distribution": calculate_type_counts(cards),
        "mana_curve": calculate_cmc_counts(cards),
        "commander": commander_name,
    }


__all__ = [
    "calculate_color_counts",
    "calculate_type_counts",
    "calculate_cmc_counts",
    "build_stats_dict",
]
