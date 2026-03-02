"""Deckbuilder module for Library Service.

Provides deck validation, analysis, and card suggestions.
"""

from library_service.deckbuilder.format_rules import (
    DeckFormat,
    FormatRules,
    FORMAT_RULES,
    BASIC_LANDS,
    get_format_rules,
    is_basic_land,
)
from library_service.deckbuilder.validator import (
    DeckValidator,
    ValidationResult,
    ValidationIssue,
)
from library_service.deckbuilder.analyzer import (
    DeckAnalyzer,
    DeckAnalysis,
    ManaCurvePoint,
    ColorDistribution,
    TypeDistribution,
)
from library_service.deckbuilder.suggester import (
    DeckSuggester,
    DeckSuggestions,
    SuggestedCard,
    SuggestionCategory,
)
from library_service.deckbuilder.stats import (
    calculate_color_counts,
    calculate_type_counts,
    calculate_cmc_counts,
    build_stats_dict,
)

__all__ = [
    # Format rules
    "DeckFormat",
    "FormatRules",
    "FORMAT_RULES",
    "BASIC_LANDS",
    "get_format_rules",
    "is_basic_land",
    # Validator
    "DeckValidator",
    "ValidationResult",
    "ValidationIssue",
    # Analyzer
    "DeckAnalyzer",
    "DeckAnalysis",
    "ManaCurvePoint",
    "ColorDistribution",
    "TypeDistribution",
    # Suggester
    "DeckSuggester",
    "DeckSuggestions",
    "SuggestedCard",
    "SuggestionCategory",
    # Stats (shared calculations)
    "calculate_color_counts",
    "calculate_type_counts",
    "calculate_cmc_counts",
    "build_stats_dict",
]
