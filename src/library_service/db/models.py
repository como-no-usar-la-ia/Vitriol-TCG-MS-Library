"""SQLAlchemy models for Library Service."""

import datetime
import uuid
from enum import StrEnum

from sqlalchemy import DateTime, Integer, String, Text, func, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for all models."""

    pass


class CardCondition(StrEnum):
    """Card condition enum."""

    MINT = "mint"
    NEAR_MINT = "near_mint"
    LIGHTLY_PLAYED = "lightly_played"
    MODERATELY_PLAYED = "moderately_played"
    HEAVILY_PLAYED = "heavily_played"
    DAMAGED = "damaged"


class AuditAction(StrEnum):
    """Audit action enum."""

    ADDED = "added"
    UPDATED = "updated"
    REMOVED = "removed"


class UserLibrary(Base):
    """User library (collection)."""

    __tablename__ = "user_library"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="My Collection")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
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

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="binder, box, sleeve, etc.",
    )
    meta_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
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


class LibraryItem(Base):
    """Card item in user library."""

    __tablename__ = "library_item"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)

    # Card identification
    catalog_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    catalog_card_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    card_name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Card properties
    quantity: Mapped[int] = mapped_column(default=1, nullable=False)
    condition: Mapped[str] = mapped_column(
        String(50),
        default=CardCondition.NEAR_MINT.value,
        nullable=False,
    )
    language: Mapped[str] = mapped_column(String(10), default="en", nullable=False)
    is_foil: Mapped[bool] = mapped_column(default=False, nullable=False)

    # Pricing and tracking
    purchase_price: Mapped[float | None] = mapped_column(nullable=True)
    current_price: Mapped[float | None] = mapped_column(nullable=True)
    last_price_update: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Metadata
    meta_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)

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
            f"<LibraryItem(id={self.id}, catalog_card_id={self.catalog_card_id}, "
            f"quantity={self.quantity})>"
        )


class LibraryItemAudit(Base):
    """Audit log for library item changes."""

    __tablename__ = "library_item_audit"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    library_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    library_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)

    # What changed
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    catalog_card_id: Mapped[str] = mapped_column(String(255), nullable=False)
    card_name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Change details
    old_values: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    new_values: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    changes: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="Diff of what changed",
    )

    # Context
    tenant_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    source: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="ingest, manual, api, etc.",
    )
    correlation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    event_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<LibraryItemAudit(id={self.id}, action={self.action}, "
            f"card_name={self.card_name})>"
        )


class OutboxEvent(Base):
    """Outbox pattern for reliable event publishing."""

    __tablename__ = "library_outbox_event"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    # Event envelope (required fields)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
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
    tenant_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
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
    failed_attempts: Mapped[int] = mapped_column(default=0, nullable=False)

    # Error tracking
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_attempt_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<OutboxEvent(id={self.id}, event_type={self.event_type}, published={self.published})>"


class ProcessedEvent(Base):
    """Track processed events for idempotency."""

    __tablename__ = "library_processed_event"
    __table_args__ = (
        UniqueConstraint("event_id", "consumer_name", name="uq_processed_event"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    consumer_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    processed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<ProcessedEvent(event_id={self.event_id}, consumer_name={self.consumer_name})>"
