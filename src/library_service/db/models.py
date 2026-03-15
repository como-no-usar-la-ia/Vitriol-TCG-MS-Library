"""SQLAlchemy models for Library Service."""

import datetime
import uuid
from enum import IntEnum

# Import shared models from mtcg_common
# OutboxEvent y ProcessedEvent se re-exportan desde este módulo via __init__.py
from mtcg_common.db.models import Base, OutboxEvent, ProcessedEvent  # noqa: F401
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column


class CardCondition(IntEnum):
    """Card condition enum - integer values for DB normalization."""

    MINT = 0
    NEAR_MINT = 1
    LIGHTLY_PLAYED = 2
    MODERATELY_PLAYED = 3
    HEAVILY_PLAYED = 4
    DAMAGED = 5


# CardCondition string conversion helpers
_CARD_CONDITION_STR_TO_INT = {
    "mint": 0,
    "near_mint": 1,
    "lightly_played": 2,
    "moderately_played": 3,
    "played": 3,  # Alias for moderately_played (API uses "played")
    "heavily_played": 4,
    "damaged": 5,
}

# Explicit mapping for int -> string (use API names)
_CARD_CONDITION_INT_TO_STR = {
    0: "mint",
    1: "near_mint",
    2: "lightly_played",
    3: "moderately_played",  # Frontend expects "moderately_played"
    4: "heavily_played",
    5: "damaged",
}


def card_condition_from_string(value: str | int) -> int:
    """Convert string value to integer enum value."""
    if isinstance(value, int):
        return value
    return _CARD_CONDITION_STR_TO_INT.get(value.lower(), 1)  # Default to near_mint


def card_condition_to_string(value: int) -> str:
    """Convert integer enum value to string."""
    return _CARD_CONDITION_INT_TO_STR.get(value, "near_mint")  # Default to near_mint


class AuditAction(IntEnum):
    """Audit action enum - integer values for DB normalization."""

    ADDED = 0
    UPDATED = 1
    REMOVED = 2


# AuditAction string conversion helpers
_AUDIT_ACTION_STR_TO_INT = {
    "added": 0,
    "updated": 1,
    "removed": 2,
}

_AUDIT_ACTION_INT_TO_STR = {v: k for k, v in _AUDIT_ACTION_STR_TO_INT.items()}


def audit_action_from_string(value: str | int) -> int:
    """Convert string value to integer enum value."""
    if isinstance(value, int):
        return value
    return _AUDIT_ACTION_STR_TO_INT.get(value.lower(), 0)  # Default to added


def audit_action_to_string(value: int) -> str:
    """Convert integer enum value to string."""
    return _AUDIT_ACTION_INT_TO_STR.get(value, "added")  # Default to added


class Tenant(Base):
    """Tenant for multi-tenancy support."""

    __tablename__ = "tenant"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    settings: Mapped[dict] = mapped_column(JSONB, default={}, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    def __repr__(self) -> str:
        return f"<Tenant(id={self.id}, code={self.code}, name={self.name})>"


class UserLibrary(Base):
    """User library (collection)."""

    __tablename__ = "user_library"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="user_library_tenant_id_user_id_key"),
        Index("idx_user_library_tenant", "tenant_id"),
        Index("idx_user_library_user", "tenant_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID, ForeignKey("tenant.id"), nullable=False,
    )
    user_id: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="My Collection")
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default={})
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<UserLibrary(id={self.id}, tenant_id={self.tenant_id}, user_id={self.user_id})>"


class LibraryLocation(Base):
    """Physical location within a library."""

    __tablename__ = "library_location"
    __table_args__ = (
        UniqueConstraint("library_id", "name", name="library_location_library_id_name_key"),
        Index("idx_library_location_library", "library_id"),
        Index("idx_library_location_type", "location_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_library.id", ondelete="CASCADE"), nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    meta: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default={}, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<LibraryLocation(id={self.id}, library_id={self.library_id}, name={self.name})>"


class Deck(Base):
    """Deck table - minimal model for foreign key reference.

    Full deck management is handled by the Deckbuilder Service.
    This model exists only for SQLAlchemy FK resolution.
    """

    __tablename__ = "deck"
    __table_args__ = (
        Index("idx_deck_tenant", "tenant_id"),
        Index("idx_deck_user", "tenant_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("uuid_generate_v4()"),
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[str] = mapped_column(String(200), nullable=False)
    game_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    format_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    commander_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("library_location.id", ondelete="SET NULL"), nullable=True,
    )
    card_count: Mapped[int] = mapped_column(default=0, nullable=False)
    estimated_price: Mapped[int | None] = mapped_column(nullable=True)  # cents
    is_public: Mapped[bool] = mapped_column(default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<Deck(id={self.id}, name={self.name})>"


class LibraryItem(Base):
    """Card item in user library.

    A card can be:
    - In a location (location_id set, deck_id NULL) - loose card in a container
    - In a deck (deck_id set, location_id NULL) - card physically in a deck
    - Unassigned (both NULL) - card not yet placed anywhere

    When in a deck:
    - is_sideboard=False: main deck card
    - is_sideboard=True: sideboard card

    The effective physical location of a card in a deck is derived from deck.location_id.
    """

    __tablename__ = "library_item"
    __table_args__ = (
        UniqueConstraint(
            "library_id", "catalog_item_id", "condition", "language", "is_foil", "location_id", "deck_id", "is_sideboard",
            name="uq_library_item_pile",
        ),
        CheckConstraint("quantity >= 0", name="library_item_quantity_check"),
        CheckConstraint(
            "NOT (location_id IS NOT NULL AND deck_id IS NOT NULL)",
            name="chk_library_item_single_placement",
        ),
        Index("idx_library_item_library", "library_id"),
        Index("idx_library_item_catalog", "library_id", "catalog_item_id"),
        Index("idx_library_item_location", "location_id"),
        Index("idx_library_item_deck", "deck_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_library.id", ondelete="CASCADE"), nullable=False,
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("library_location.id", ondelete="SET NULL"), nullable=True,
    )
    deck_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("deck.id", ondelete="SET NULL"), nullable=True,
    )

    # Card identification - references catalog_item table (FK enforced at DB level,
    # not in SQLAlchemy model since catalog_item belongs to catalog service)
    catalog_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False)

    # Card properties
    quantity: Mapped[int] = mapped_column(default=1, nullable=False)

    # Card condition - SMALLINT enum: 0=mint, 1=near_mint, 2=lightly_played, 3=moderately_played, 4=heavily_played, 5=damaged
    condition: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=CardCondition.NEAR_MINT.value,
    )
    language: Mapped[str] = mapped_column(String(10), default="en", nullable=False)
    is_foil: Mapped[bool] = mapped_column(default=False, nullable=False)

    # Deck-specific: is this in the main deck or sideboard?
    is_sideboard: Mapped[bool] = mapped_column(default=False, nullable=False)

    # Tags and notes
    tags: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=[])
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Pricing
    purchase_price: Mapped[int | None] = mapped_column(nullable=True)  # Stored as cents/integer
    purchase_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)

    # Timestamps
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<LibraryItem(id={self.id}, catalog_item_id={self.catalog_item_id}, "
            f"quantity={self.quantity})>"
        )


class DeckCard(Base):
    """Carta en la lista de un mazo (decklist).

    Representa "quiero esta carta en mi mazo" independientemente de si el usuario
    posee físicamente una copia. Desacoplado de LibraryItem (inventario físico).

    La disponibilidad real se calcula cruzando con LibraryItem por canonical_name:
        proxy_count = MAX(0, quantity - owned_count)
    donde owned_count = cartas físicas del usuario no asignadas a otros mazos.

    preferred_print_id permite elegir una versión/arte distinta para imprimir el
    proxy (puede diferir de catalog_item_id que es la carta canónica para reglas).
    """

    __tablename__ = "deck_card"
    __table_args__ = (
        UniqueConstraint(
            "deck_id", "catalog_item_id", "is_sideboard",
            name="uq_deck_card_per_deck",
        ),
        CheckConstraint("quantity >= 1", name="chk_deck_card_quantity_min"),
        CheckConstraint("quantity <= 99", name="chk_deck_card_quantity_max"),
        Index("idx_deck_card_deck_id", "deck_id"),
        Index("idx_deck_card_catalog", "deck_id", "catalog_item_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("uuid_generate_v4()"),
    )
    deck_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("deck.id", ondelete="CASCADE"),
        nullable=False,
    )
    # FK no declarada a catalog_item: pertenece a otro servicio (catalog).
    # Integridad referencial garantizada a nivel de aplicación.
    catalog_item_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    # Versión preferida para impresión de proxy. NULL → usar catalog_item_id.
    preferred_print_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_sideboard: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<DeckCard(id={self.id}, deck_id={self.deck_id}, "
            f"catalog_item_id={self.catalog_item_id}, quantity={self.quantity})>"
        )


class LibraryItemAudit(Base):
    """Audit log for library item changes."""

    __tablename__ = "library_item_audit"
    __table_args__ = (
        Index("idx_library_audit_item", "library_item_id"),
        Index("idx_library_audit_library", "library_id"),
        Index("idx_library_audit_time", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    library_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    library_id: Mapped[uuid.UUID] = mapped_column(nullable=False)

    # What changed - SMALLINT enum: 0=added, 1=updated, 2=removed
    action: Mapped[int] = mapped_column(
        SmallInteger,
        default=AuditAction.ADDED.value,
        nullable=False,
    )
    delta: Mapped[dict] = mapped_column(JSONB, nullable=False)

    # Context
    actor: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Timestamp
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        action_str = audit_action_to_string(self.action)
        return (
            f"<LibraryItemAudit(id={self.id}, action={action_str}, "
            f"occurred_at={self.occurred_at})>"
        )

