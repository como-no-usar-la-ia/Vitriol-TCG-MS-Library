"""MTG Format Rules - Constants and rules for deck validation.

Each format has specific rules for:
- Minimum deck size
- Maximum copies of a card (excluding basic lands)
- Sideboard size
- Banned/restricted lists
"""

from dataclasses import dataclass
from enum import Enum


class DeckFormat(str, Enum):
    """Supported MTG formats."""

    STANDARD = "standard"
    MODERN = "modern"
    LEGACY = "legacy"
    VINTAGE = "vintage"
    COMMANDER = "commander"
    PIONEER = "pioneer"
    PAUPER = "pauper"


@dataclass(frozen=True)
class FormatRules:
    """Rules for a specific MTG format."""

    format_name: str
    min_main_deck: int
    max_main_deck: int | None  # None = no limit
    max_copies: int  # Max copies of a card (excluding basic lands)
    sideboard_size: int | None  # None = no sideboard
    requires_commander: bool
    commander_in_deck: bool  # Commander counts toward deck size
    banned_cards: frozenset[str]  # Card names
    restricted_cards: frozenset[str]  # Card names (max 1 copy in Vintage)


# Basic lands are exempt from copy limits
BASIC_LANDS = frozenset({
    "Plains", "Island", "Swamp", "Mountain", "Forest",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest",
    "Wastes",  # Colorless basic land
})

# Format-specific banned lists (partial - most common bans)
# Full lists should be fetched from Scryfall or maintained separately
STANDARD_BANNED: frozenset[str] = frozenset({
    # Currently no cards banned in Standard (changes frequently)
})

MODERN_BANNED: frozenset[str] = frozenset({
    "Deathrite Shaman", "Gitaxian Probe", "Golgari Grave-Troll",
    "Green Sun's Zenith", "Krark-Clan Ironworks", "Mental Misstep",
    "Ponder", "Preordain", "Rite of Flame", "Seething Song",
    "Second Sunrise", "Sensei's Divining Top", "Skullclamp",
    "Splinter Twin", "Summer Bloom", "Treasure Cruise",
    "Uro, Titan of Nature's Wrath", "Mystic Sanctuary", "Oko, Thief of Crowns",
    "Oath of Nissa", "Once Upon a Time", "Simian Spirit Guide",
    "Tibalt's Trickery", "Lurrus of the Dream-Den", "Yorion, Sky Nomad",
    "Dreadhorde Arcanist", "Ragavan, Nimble Pilferer", "Murktide Regent",
})

LEGACY_BANNED: frozenset[str] = frozenset({
    "Ancestral Recall", "Balance", "Bazaar of Baghdad", "Black Lotus",
    "Black Vise", "Channel", "Chaos Orb", "Contract from Below",
    "Darkpact", "Demonic Attorney", "Demonic Consultation", "Demonic Tutor",
    "Disharmony", "Divine Intervention", "Falling Star", "Fastbond",
    "Flash", "Imperial Seal", "Jeweled Bird", "Mana Crypt", "Mana Drain",
    "Mana Vault", "Memory Jar", "Mind Twist", "Mind's Desire", "Mishra's Workshop",
    "Necropotence", "Oko, Thief of Crowns", "Rebirth", "Shahrazad",
    "Sol Ring", "Survival of the Fittest", "Tempest Efreet", "Time Vault",
    "Time Walk", "Timmerian Fiends", "Tolarian Academy", "Underworld Breach",
    "Vampiric Tutor", "Wheel of Fortune", "Zirda, the Dawnwaker",
})

VINTAGE_BANNED: frozenset[str] = frozenset({
    # In Vintage, these are restricted to 1 copy (see restricted_cards)
    "Chaos Orb", "Falling Star", "Shahrazad",  # Actually banned (not playable)
})

VINTAGE_RESTRICTED: frozenset[str] = frozenset({
    "Ancestral Recall", "Black Lotus", "Brainstorm", "Chalice of the Void",
    "Channel", "Demonic Consultation", "Demonic Tutor", "Dig Through Time",
    "Dockside Extortionist", "Echo of Eons", "Flash", "Force of Will",
    "Gitaxian Probe", "Golos, Tireless Pilgrim", "Gush", "Hullbreacher",
    "Imperial Seal", "Jace, the Mind Sculptor", "Jeweled Lotus", "Library of Alexandria",
    "Lion's Eye Diamond", "Lodestone Golem", "Lotus Petal", "Mana Crypt",
    "Mana Vault", "Memory Jar", "Mental Misstep", "Mishra's Workshop",
    "Monastery Mentor", "Mox Emerald", "Mox Jet", "Mox Pearl", "Mox Ruby",
    "Mox Sapphire", "Mystic Forge", "Mystic Sanctuary", "Necropotence",
    "Narset, Parter of Veils", "Oko, Thief of Crowns", "Oracle's Vault",
    "Ponder", "Preordain", "Ragavan, Nimble Pilferer", "Sensei's Divining Top",
    "Skullclamp", "Sol Ring", "Strip Mine", "Thassa's Oracle", "Time Vault",
    "Time Walk", "Timetwister", "Tinker", "Tolarian Academy", "Treasure Cruise",
    "Trinisphere", "Underworld Breach", "Vampiric Tutor", "Wheel of Fortune",
    "Windfall", "Wrenn and Six", "Yuriko, the Tiger's Shadow", "Zirda, the Dawnwaker",
})

COMMANDER_BANNED: frozenset[str] = frozenset({
    "Ancestral Recall", "Balance", "Bazaar of Baghdad", "Black Lotus",
    "Channel", "Chaos Orb", "Coalition Victory", "Contract from Below",
    "Darkpact", "Demonic Attorney", "Demonic Tutor", "Doomsday",
    "Earl of Squirrel", "Emrakul, the Aeons Torn", "Falling Star", "Fastbond",
    "Flash", "Gifts Ungiven", "Griselbrand", "Hullbreacher", "Imperial Seal",
    "Jeweled Bird", "Karakas", "Leovold, Emissary of Trest", "Library of Alexandria",
    "Limited Resources", "Lutri, the Spellchaser", "Mox Emerald", "Mox Jet",
    "Mox Pearl", "Mox Ruby", "Mox Sapphire", "Nahiri, the Lithomancer",
    "Panoptic Mirror", "Paradox Engine", "Primeval Titan", "Prophet of Kruphix",
    "Recurring Nightmare", "Rofellos, Llanowar Emissary", "Shahrazad",
    "Sivitri Scarzam", "Sundering Titan", "Sway of the Stars",
    "Sylvan Primordial", "Talent of the Prophet", "Tempest Efreet", "Time Vault",
    "Time Walk", "Timmerian Fiends", "Tinker", "Tolarian Academy", "Trade Secrets",
    "Upheaval", "Vampiric Tutor", "Winota, Joiner of Forces", "Worldfire",
    "Yawgmoth's Bargain", "Zirda, the Dawnwaker",
})

PIONEER_BANNED: frozenset[str] = frozenset({
    "Balustrade Spy", "Bloodstained Mire", "Containment Priest", "Dig Through Time",
    "Flooded Strand", "Inverter of Truth", "Kethis, the Hidden Hand",
    "Leyline of Abundance", "Nexus of Fate", "Oko, Thief of Crowns",
    "Once Upon a Time", "Polluted Delta", "Teferi, Time Raveler",
    "Underworld Breach", "Uro, Titan of Nature's Wrath", "Veil of Summer",
    "Wilderness Reclamation", "Windswept Heath", "Wooded Foothills",
})

PAUPER_BANNED: frozenset[str] = frozenset({
    "Arcum's Astrolabe", "Atog", "Bonder's Ornament", "Chatterstorm",
    "Cloud of Faeries", "Cloudpost", "Cranial Plating", "Daze",
    "Deceiver of Form", "Disciple of the Vault", "Empty the Warrens",
    "Frantic Search", "Glimmerpost", "Gitaxian Probe", "Grapeshot",
    "High Tide", "Hymn to Tourach", "Invigorate", "Mystic Sanctuary",
    "Peregrine Drake", "Prophetic Prism", "Sinkhole", "Sojourner's Companion",
    "Stirring Bard", "Temporal Fissure", "Treasure Cruise", "Undying Evil",
})


# Format rules registry
FORMAT_RULES: dict[str, FormatRules] = {
    DeckFormat.STANDARD.value: FormatRules(
        format_name="Standard",
        min_main_deck=60,
        max_main_deck=None,
        max_copies=4,
        sideboard_size=15,
        requires_commander=False,
        commander_in_deck=False,
        banned_cards=STANDARD_BANNED,
        restricted_cards=frozenset(),
    ),
    DeckFormat.MODERN.value: FormatRules(
        format_name="Modern",
        min_main_deck=60,
        max_main_deck=None,
        max_copies=4,
        sideboard_size=15,
        requires_commander=False,
        commander_in_deck=False,
        banned_cards=MODERN_BANNED,
        restricted_cards=frozenset(),
    ),
    DeckFormat.LEGACY.value: FormatRules(
        format_name="Legacy",
        min_main_deck=60,
        max_main_deck=None,
        max_copies=4,
        sideboard_size=15,
        requires_commander=False,
        commander_in_deck=False,
        banned_cards=LEGACY_BANNED,
        restricted_cards=frozenset(),
    ),
    DeckFormat.VINTAGE.value: FormatRules(
        format_name="Vintage",
        min_main_deck=60,
        max_main_deck=None,
        max_copies=4,  # Some cards restricted to 1
        sideboard_size=15,
        requires_commander=False,
        commander_in_deck=False,
        banned_cards=VINTAGE_BANNED,
        restricted_cards=VINTAGE_RESTRICTED,
    ),
    DeckFormat.COMMANDER.value: FormatRules(
        format_name="Commander",
        min_main_deck=99,  # 99 + 1 commander = 100
        max_main_deck=99,
        max_copies=1,  # Singleton format
        sideboard_size=None,  # No sideboard in Commander
        requires_commander=True,
        commander_in_deck=False,  # Commander is separate from the 99
        banned_cards=COMMANDER_BANNED,
        restricted_cards=frozenset(),
    ),
    DeckFormat.PIONEER.value: FormatRules(
        format_name="Pioneer",
        min_main_deck=60,
        max_main_deck=None,
        max_copies=4,
        sideboard_size=15,
        requires_commander=False,
        commander_in_deck=False,
        banned_cards=PIONEER_BANNED,
        restricted_cards=frozenset(),
    ),
    DeckFormat.PAUPER.value: FormatRules(
        format_name="Pauper",
        min_main_deck=60,
        max_main_deck=None,
        max_copies=4,
        sideboard_size=15,
        requires_commander=False,
        commander_in_deck=False,
        banned_cards=PAUPER_BANNED,
        restricted_cards=frozenset(),
    ),
}


def get_format_rules(format_name: str) -> FormatRules | None:
    """Get format rules by format name.

    Args:
        format_name: Format name (e.g., "standard", "commander")

    Returns:
        FormatRules if found, None otherwise
    """
    return FORMAT_RULES.get(format_name.lower())


def is_basic_land(card_name: str) -> bool:
    """Check if a card is a basic land.

    Args:
        card_name: Card name

    Returns:
        True if basic land, False otherwise
    """
    return card_name in BASIC_LANDS


__all__ = [
    "DeckFormat",
    "FormatRules",
    "FORMAT_RULES",
    "BASIC_LANDS",
    "get_format_rules",
    "is_basic_land",
]
