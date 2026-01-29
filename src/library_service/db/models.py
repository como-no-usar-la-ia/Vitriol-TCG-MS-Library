"""SQLAlchemy models for Library Service."""

import datetime
import uuid
from enum import StrEnum

from sqlalchemy import Date, DateTime, Integer, String, Text, func, text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, ENUM, JSONB, UUID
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

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID, nullable=False, index=True)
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

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="binder, box, sleeve, etc.",
    )
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default={}, server_default="{}")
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

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuid_generate_v4()"))
    library_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)

    # Card identification - references catalog_item table
    catalog_item_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)

    # Card properties
    quantity: Mapped[int] = mapped_column(default=1, nullable=False)
    condition: Mapped[str] = mapped_column(
        String(20),
        default=CardCondition.NEAR_MINT.value,
        nullable=True,  # Made nullable since condition_enum is the actual constraint
    )
    condition_enum: Mapped[CardCondition] = mapped_column(
        ENUM(
            CardCondition.MINT.value,
            CardCondition.NEAR_MINT.value,
            CardCondition.LIGHTLY_PLAYED.value,
            CardCondition.MODERATELY_PLAYED.value,
            CardCondition.HEAVILY_PLAYED.value,
            CardCondition.DAMAGED.value,
            name="card_condition",
            create_type=False,
        ),
        default=CardCondition.NEAR_MINT.value,
        nullable=False,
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

    # What changed
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    action_enum: Mapped[AuditAction] = mapped_column(
        ENUM(
            AuditAction.ADDED.value,
            AuditAction.UPDATED.value,
            AuditAction.REMOVED.value,
            name="audit_action",
            create_type=False,
        ),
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
        return (
            f"<LibraryItemAudit(id={self.id}, action={self.action}, "
            f"card_name={self.card_name})>"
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
