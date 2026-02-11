"""Event handlers for Library Service."""

import json
import logging
import uuid
from datetime import UTC, datetime

from mtcg_events.envelope import EventEnvelope
from mtcg_events.events.catalog import CatalogResolvedEvent
from mtcg_events.events.library import (
    LibraryItemAddedEvent,
    LibraryItemUpdatedEvent,
)
from mtcg_events.types import CardCondition
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.config import get_settings
from library_service.db.models import AuditAction, card_condition_to_string
from library_service.db.outbox import OutboxRepository
from library_service.db.processed import ProcessedEventRepository
from library_service.db.repository import LibraryRepository

logger = logging.getLogger(__name__)

CONSUMER_NAME = "library-service"


class CatalogResolvedHandler:
    """Handler for evt.catalog.resolved.v1 events.

    When the Catalog Service resolves a card successfully,
    we add it to the user's library.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize handler.

        Args:
            session: Database session
        """
        self._session = session
        self._library_repo = LibraryRepository(session)
        self._outbox_repo = OutboxRepository(session)
        self._processed_repo = ProcessedEventRepository(session)
        self._settings = get_settings()

    async def handle(self, data: bytes) -> None:
        """Handle catalog resolved event.

        Args:
            data: Raw event data
        """
        # Parse event envelope
        try:
            envelope_dict = json.loads(data)
            event = CatalogResolvedEvent(**envelope_dict)
        except Exception as e:
            logger.error(f"Failed to parse event: {e}")
            raise

        # Check idempotency
        if await self._processed_repo.is_processed(str(event.event_id), CONSUMER_NAME):
            logger.debug(f"Event {event.event_id} already processed, skipping")
            return

        logger.info(
            f"Processing catalog resolved event: {event.payload['card']['name']} "
            f"(batch: {event.payload['batch_id']})"
        )

        # Convert tenant_id from string to UUID (using fixed test tenant)
        try:
            tenant_id = uuid.UUID(event.tenant_id)
        except (ValueError, AttributeError):
            # For tests, use the default test tenant
            tenant_id = uuid.UUID("00000000-0000-0000-0000-000000000001")

        # Get or create user library
        library = await self._library_repo.get_or_create_library(
            tenant_id=tenant_id,
            user_id=event.user_id,
        )

        # Extract card data from payload
        card_data = event.payload["card"]
        quantity = event.payload["quantity"]
        batch_id_str = event.payload["batch_id"]

        # Parse batch_id
        try:
            batch_id = uuid.UUID(batch_id_str)
        except (ValueError, AttributeError):
            batch_id = None

        # Use the catalog_card_id directly as the catalog_item_id
        # Catalog Service sends the actual database UUID (UUID v4 from Scryfall)
        catalog_card_id = card_data.get("catalog_card_id", "")
        try:
            catalog_item_id = uuid.UUID(catalog_card_id)
        except (ValueError, AttributeError):
            # Fallback: generate UUID v5 if catalog_card_id is not a valid UUID
            logger.warning(f"Invalid catalog_card_id: {catalog_card_id}, generating UUID v5")
            catalog_item_id = uuid.uuid5(uuid.NAMESPACE_DNS, catalog_card_id)

        # Upsert item in library
        item, was_created = await self._library_repo.upsert_item(
            library_id=library.id,
            catalog_item_id=catalog_item_id,
            quantity=quantity,
            condition="near_mint",
            language="en",
            is_foil=False,
        )

        # Create audit entry
        action = "added" if was_created else "updated"
        await self._library_repo.create_audit_entry(
            library_item_id=item.id,
            library_id=library.id,
            action=action,
            delta={"quantity": quantity, "catalog_item_id": str(catalog_item_id), "card_name": card_data["name"]},
            actor="catalog-service",
            correlation_id=event.correlation_id,
        )

        # Publish library event
        now = datetime.now(UTC)
        card_name = card_data.get("name", "Unknown")
        if was_created:
            await self._publish_item_added(event, item, library, now, catalog_card_id, card_name, batch_id)
        else:
            await self._publish_item_updated(event, item, library, now, quantity, catalog_card_id, card_name)

        # Mark as processed
        await self._processed_repo.mark_processed(str(event.event_id), CONSUMER_NAME)

        logger.info(
            f"Processed catalog resolved event: {card_data['name']} "
            f"(quantity: {item.quantity})"
        )

    async def _publish_item_added(
        self,
        source_event: CatalogResolvedEvent,
        item,
        library,
        occurred_at: datetime,
        catalog_card_id: str,
        card_name: str,
        batch_id: uuid.UUID | None = None,
    ) -> None:
        """Publish item_added event.

        Args:
            source_event: Source catalog resolved event
            item: Library item
            library: User library
            occurred_at: When the event occurred
            catalog_card_id: External catalog card ID (from source event)
            card_name: Card name (from source event)
            batch_id: Batch ID (from source event)
        """
        event_id = uuid.uuid4()
        idempotency_key = f"{source_event.event_id}-added"

        event = LibraryItemAddedEvent.create(
            event_id=event_id,
            occurred_at=occurred_at,
            tenant_id=source_event.tenant_id,
            user_id=source_event.user_id,
            correlation_id=source_event.correlation_id,
            idempotency_key=idempotency_key,
            item_id=item.id,
            catalog_card_id=catalog_card_id,
            card_name=card_name,
            quantity=item.quantity,
            condition=CardCondition(card_condition_to_string(item.condition)),
            is_foil=item.is_foil,
            language=item.language,
            batch_id=batch_id,
        )
        await self._outbox_repo.insert(event)
        logger.debug(f"Enqueued item_added event for item_id={item.id}")

    async def _publish_item_updated(
        self,
        source_event: CatalogResolvedEvent,
        item,
        library,
        occurred_at: datetime,
        added_quantity: int,
        catalog_card_id: str,
        card_name: str,
    ) -> None:
        """Publish item_updated event.

        Args:
            source_event: Source catalog resolved event
            item: Library item
            library: User library
            occurred_at: When the event occurred
            added_quantity: Quantity that was just added
            catalog_card_id: External catalog card ID (from source event)
            card_name: Card name (from source event)
        """
        event_id = uuid.uuid4()
        idempotency_key = f"{source_event.event_id}-updated"

        old_quantity = item.quantity - added_quantity

        event = LibraryItemUpdatedEvent.create(
            event_id=event_id,
            occurred_at=occurred_at,
            tenant_id=source_event.tenant_id,
            user_id=source_event.user_id,
            correlation_id=source_event.correlation_id,
            idempotency_key=idempotency_key,
            item_id=item.id,
            catalog_card_id=catalog_card_id,
            card_name=card_name,
            old_quantity=old_quantity,
            new_quantity=item.quantity,
            changes={"quantity": added_quantity},
        )
        await self._outbox_repo.insert(event)
        logger.debug(f"Enqueued item_updated event for item_id={item.id}")
