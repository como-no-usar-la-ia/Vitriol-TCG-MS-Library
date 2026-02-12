"""SQLAlchemy models for Library Service."""

import datetime
import uuid
from enum import IntEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
    text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for all models."""

    pass


class CatalogItem(Base):
    """Catalog item table - owned by Catalog Service (read-only for Library Service).

    Used for joins to get card information.
    """

    __tablename__ = "catalog_item"

    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)

    # Game and set
    game_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    set_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    set_name: Mapped[str | None] = mapped_column(String(300), nullable=True, index=True)
    collector_number: Mapped[str] = mapped_column(String(20), nullable=False)

    # Card identity
    canonical_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)

    # Card details
    rarity: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    type_line: Mapped[str | None] = mapped_column(String(300), nullable=True)
    oracle_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Mana
    mana_cost: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cmc: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)

    # Attributes (JSONB with power, toughness, loyalty, etc.)
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=lambda: {})

    # Images
    image_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_uri_small: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Release info
    released_at: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)

    # Prices (stored as integers in cents/eurocents)
    price_usd: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    price_usd_foil: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    price_eur: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    # Flags
    is_reprint: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_digital: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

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
        return f"<CatalogItem(id={self.id}, name={self.canonical_name})>"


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
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID, ForeignKey("tenant.id"), nullable=False, index=True,
    )
    user_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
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
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_library.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="binder, box, sleeve, etc.",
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

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("uuid_generate_v4()"),
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    game_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    format_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    commander_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("library_location.id", ondelete="SET NULL"), nullable=True, index=True,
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

    The effective physical location of a card in a deck is derived from deck.location_id.
    """

    __tablename__ = "library_item"
    __table_args__ = (
        UniqueConstraint(
            "library_id", "catalog_item_id", "condition", "language", "is_foil", "location_id", "deck_id",
            name="uq_library_item_pile",
        ),
        CheckConstraint("quantity >= 0", name="library_item_quantity_check"),
        CheckConstraint(
            "NOT (location_id IS NOT NULL AND deck_id IS NOT NULL)",
            name="chk_library_item_single_placement",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_library.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("library_location.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    deck_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("deck.id", ondelete="SET NULL"), nullable=True, index=True,
    )

    # Card identification - references catalog_item table (FK enforced at DB level,
    # not in SQLAlchemy model since catalog_item belongs to catalog service)
    catalog_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)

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


class LibraryItemAudit(Base):
    """Audit log for library item changes."""

    __tablename__ = "library_item_audit"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    library_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    library_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)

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


class OutboxEvent(Base):
    """Outbox pattern for reliable event publishing (UNIFIED)."""

    __tablename__ = "outbox_event_unified"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("uuid_generate_v4()"),
    )
    service_name: Mapped[str] = mapped_column(String(50), nullable=False, default="library", index=True)

    # Event envelope (required fields)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    producer: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="library-service",
    )

    # Partitioning and routing
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    partition_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tenant_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    correlation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)

    # Event payload
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)

    # Publishing status
    published: Mapped[bool] = mapped_column(default=False, nullable=False, index=True)
    published_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    retry_count: Mapped[int] = mapped_column(default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_attempt_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Unique constraint
    __table_args__ = (
        UniqueConstraint("service_name", "event_id", name="uq_outbox_event_unified"),
    )

    def __repr__(self) -> str:
        return f"<OutboxEvent(id={self.id}, service_name={self.service_name}, event_type={self.event_type}, published={self.published})>"


class ProcessedEvent(Base):
    """Track processed events for idempotency (UNIFIED)."""

    __tablename__ = "processed_event_unified"
    __table_args__ = (
        UniqueConstraint("service_name", "event_id", "consumer_name", name="uq_processed_event_unified"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("uuid_generate_v4()"),
    )
    service_name: Mapped[str] = mapped_column(String(50), nullable=False, default="library", index=True)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    consumer_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    processed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<ProcessedEvent(service_name={self.service_name}, event_id={self.event_id}, consumer_name={self.consumer_name})>"
