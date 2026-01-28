"""Library service - business logic for user collections."""

import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mtcg_events.types import CardCondition

from library_service.db.models import LibraryItem
from library_service.db.repository import LibraryRepository
from mtcg_events.events.library import (
    LibraryItemAddedEvent,
    LibraryItemRemovedEvent,
    LibraryItemUpdatedEvent,
)

logger = logging.getLogger(__name__)


class LibraryService:
    """Service for library business logic.

    This service encapsulates the core business operations for managing
    user card collections.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize library service.

        Args:
            session: Database session
        """
        self._session = session
        self._repo = LibraryRepository(session)

    async def get_user_library(
        self,
        tenant_id: str,
        user_id: str,
        create_if_missing: bool = True,
    ):
        """Get user's library.

        Args:
            tenant_id: Tenant ID
            user_id: User ID
            create_if_missing: Create library if it doesn't exist

        Returns:
            UserLibrary instance
        """
        if create_if_missing:
            return await self._repo.get_or_create_library(tenant_id, user_id)
        return await self._repo.get_library_by_id

    async def add_card(
        self,
        tenant_id: str,
        user_id: str,
        catalog_card_id: str,
        card_name: str,
        quantity: int = 1,
        condition: str = CardCondition.NEAR_MINT.value,
        language: str = "en",
        is_foil: bool = False,
        source: str = "manual",
        correlation_id: str | None = None,
    ) -> LibraryItem:
        """Add a card to the user's library.

        Args:
            tenant_id: Tenant ID
            user_id: User ID
            catalog_card_id: Catalog card ID
            card_name: Card name
            quantity: Quantity to add
            condition: Card condition
            language: Card language
            is_foil: Foil status
            source: Source of addition (manual, ingest, api)
            correlation_id: Correlation ID for tracking

        Returns:
            Created or updated LibraryItem
        """
        library = await self._repo.get_or_create_library(tenant_id, user_id)

        # Generate catalog_item_id (in real implementation, resolve from catalog)
        catalog_item_id = uuid.uuid5(uuid.NAMESPACE_DNS, catalog_card_id)

        item, was_created = await self._repo.upsert_item(
            library_id=library.id,
            catalog_item_id=catalog_item_id,
            catalog_card_id=catalog_card_id,
            card_name=card_name,
            quantity=quantity,
            condition=condition,
            language=language,
            is_foil=is_foil,
        )

        # Create audit entry
        action = "added" if was_created else "updated"
        await self._repo.create_audit_entry(
            library_item_id=item.id,
            library_id=library.id,
            action=action,
            catalog_card_id=catalog_card_id,
            card_name=card_name,
            tenant_id=tenant_id,
            user_id=user_id,
            source=source,
            new_values={"quantity": item.quantity},
            correlation_id=correlation_id,
        )

        logger.info(
            f"{action.capitalize()} card {card_name} to {tenant_id}:{user_id} "
            f"(quantity: {item.quantity})"
        )

        return item

    async def remove_card(
        self,
        tenant_id: str,
        user_id: str,
        item_id: uuid.UUID,
        reason: str = "user_action",
        correlation_id: str | None = None,
    ) -> bool:
        """Remove a card from the user's library.

        Args:
            tenant_id: Tenant ID
            user_id: User ID
            item_id: Item ID to remove
            reason: Reason for removal
            correlation_id: Correlation ID for tracking

        Returns:
            True if removed, False if not found
        """
        library = await self._repo.get_or_create_library(tenant_id, user_id)
        item = await self._repo.get_item_by_id(item_id)

        if not item or item.library_id != library.id:
            return False

        # Store for audit
        old_values = {
            "catalog_card_id": item.catalog_card_id,
            "card_name": item.card_name,
            "quantity": item.quantity,
        }

        # Delete
        deleted = await self._repo.delete_item(item_id)
        if deleted:
            # Create audit entry
            await self._repo.create_audit_entry(
                library_item_id=item_id,
                library_id=library.id,
                action="removed",
                catalog_card_id=item.catalog_card_id,
                card_name=item.card_name,
                tenant_id=tenant_id,
                user_id=user_id,
                source="api",
                old_values=old_values,
                correlation_id=correlation_id,
            )

            logger.info(
                f"Removed card {item.card_name} from {tenant_id}:{user_id} "
                f"(reason: {reason})"
            )

        return deleted

    async def get_collection_summary(
        self,
        tenant_id: str,
        user_id: str,
    ) -> dict[str, Any]:
        """Get summary of user's collection.

        Args:
            tenant_id: Tenant ID
            user_id: User ID

        Returns:
            Dictionary with collection summary
        """
        library = await self._repo.get_or_create_library(tenant_id, user_id)
        stats = await self._repo.get_stats(library.id)

        return {
            "library_id": str(library.id),
            "tenant_id": tenant_id,
            "user_id": user_id,
            "total_items": stats["total_items"],
            "total_cards": stats["total_cards"],
            "foil_items": stats["foil_items"],
        }
