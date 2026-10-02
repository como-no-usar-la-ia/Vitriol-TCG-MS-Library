"""Library repository for managing user collections."""

import logging
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Float, Integer, and_, cast, delete, desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.contextvars import get_contextvars

from library_service.db.models import (
    Deck,
    DeckCard,
    LibraryItem,
    LibraryItemAudit,
    LibraryLocation,
    Tenant,
    UserLibrary,
    audit_action_from_string,
    card_condition_from_string,
)

logger = logging.getLogger(__name__)

# Import shared catalog models for joins - shared database
try:
    from mtcg_common.db.catalog import CatalogItem, Game
except ImportError:
    CatalogItem = None  # type: ignore[misc,assignment]
    Game = None  # type: ignore[misc,assignment]
    logger.warning("CatalogItem model not available - catalog filters disabled")


class LibraryRepository:
    """Repository for user library operations."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize repository.

        Args:
            session: SQLAlchemy async session
        """
        self._session = session

    async def _ensure_tenant_exists(self, tenant_id: uuid.UUID) -> None:
        """Ensure tenant record exists, auto-provisioning if needed.

        Args:
            tenant_id: Tenant UUID to check/create
        """
        result = await self._session.execute(
            select(Tenant).where(Tenant.id == tenant_id)
        )
        if result.scalar_one_or_none() is None:
            tenant = Tenant(
                id=tenant_id,
                code=f"auto-{str(tenant_id)[:8]}",
                name="Auto-provisioned Tenant",
            )
            self._session.add(tenant)
            await self._session.flush()
            logger.warning(f"Auto-provisioned tenant {tenant_id} — expected only during first library creation")

    async def get_or_create_library(
        self,
        tenant_id: uuid.UUID,
        user_id: str,
        name: str = "My Collection",
    ) -> UserLibrary:
        """Get or create user library.

        Args:
            tenant_id: Tenant UUID (auto-provisioned if not exists)
            user_id: User identifier
            name: Library name (for new libraries)

        Returns:
            UserLibrary instance
        """
        result = await self._session.execute(
            select(UserLibrary).where(
                and_(
                    UserLibrary.tenant_id == tenant_id,
                    UserLibrary.user_id == user_id,
                )
            )
        )
        library = result.scalar_one_or_none()

        if library is None:
            existing_tenants = await self._get_other_tenant_ids(user_id, tenant_id)
            if existing_tenants:
                logger.warning(
                    f"Identity mismatch: user {user_id} has libraries in other tenants "
                    f"{[str(t) for t in existing_tenants]}; creating empty library "
                    f"in tenant {tenant_id}",
                    extra={
                        "user_id": user_id,
                        "existing_tenants": [str(t) for t in existing_tenants],
                        "tenant_id": str(tenant_id),
                        "request_id": get_contextvars().get("request_id"),
                    },
                )
            await self._ensure_tenant_exists(tenant_id)
            library = UserLibrary(
                tenant_id=tenant_id,
                user_id=user_id,
                name=name,
            )
            self._session.add(library)
            await self._session.flush()
            logger.info(f"Created new library for {tenant_id}:{user_id}")

        return library

    async def _get_other_tenant_ids(
        self,
        user_id: str,
        exclude_tenant_id: uuid.UUID,
    ) -> list[uuid.UUID]:
        """List tenants (other than the current one) where the user has a library.

        Args:
            user_id: User identifier
            exclude_tenant_id: Current tenant to exclude

        Returns:
            Tenant UUIDs where the user already has a library
        """
        result = await self._session.execute(
            select(UserLibrary.tenant_id).where(
                and_(
                    UserLibrary.user_id == user_id,
                    UserLibrary.tenant_id != exclude_tenant_id,
                )
            )
        )
        return list(result.scalars().all())

    async def get_library_by_id(self, library_id: uuid.UUID) -> UserLibrary | None:
        """Get library by ID.

        Args:
            library_id: Library UUID

        Returns:
            UserLibrary instance or None
        """
        result = await self._session.execute(
            select(UserLibrary).where(UserLibrary.id == library_id)
        )
        return result.scalar_one_or_none()

    async def create_location(
        self,
        library_id: uuid.UUID,
        name: str,
        description: str | None = None,
        location_type: str | None = None,
    ) -> LibraryLocation:
        """Create a new location in the library.

        Args:
            library_id: Library UUID
            name: Location name
            description: Optional description
            location_type: Type (binder, box, etc.)

        Returns:
            LibraryLocation instance
        """
        location = LibraryLocation(
            library_id=library_id,
            name=name,
            description=description,
            location_type=location_type,
        )
        self._session.add(location)
        await self._session.flush()
        return location

    async def get_locations(self, library_id: uuid.UUID) -> list[LibraryLocation]:
        """Get all locations for a library.

        Args:
            library_id: Library UUID

        Returns:
            List of LibraryLocation instances
        """
        result = await self._session.execute(
            select(LibraryLocation)
            .where(LibraryLocation.library_id == library_id)
            .order_by(LibraryLocation.name)
        )
        return list(result.scalars().all())

    async def get_items(
        self,
        library_id: uuid.UUID,
        page: int = 1,
        limit: int = 50,
        search: str | None = None,
        condition: str | None = None,
        is_foil: bool | None = None,
        set_code: str | None = None,
        colors: list[str] | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        catalog_item_id: str | None = None,
        location_id: uuid.UUID | None = None,
        is_for_sale: bool | None = None,
    ) -> tuple[list[LibraryItem], int]:
        """Get items from library with pagination and filtering.

        Args:
            library_id: Library UUID
            page: Page number (1-indexed)
            limit: Items per page
            search: Search term for card name
            condition: Filter by condition
            is_foil: Filter by foil status
            set_code: Filter by set code (e.g., "dmu", "neo")
            colors: Filter by color identity (e.g., ["U", "B"] for UB cards)
            min_price: Filter by minimum USD price
            max_price: Filter by maximum USD price
            catalog_item_id: Filter by specific catalog item ID (exact match)
            location_id: Filter by location UUID (exact match)

        Returns:
            Tuple of (items list, total count)
        """
        # Build base query with optional catalog join for advanced filters
        needs_catalog_join = (
            search is not None
            or set_code is not None
            or colors is not None
            or min_price is not None
            or max_price is not None
        )

        if needs_catalog_join and CatalogItem is not None:
            query = (
                select(LibraryItem)
                .join(CatalogItem, LibraryItem.catalog_item_id == CatalogItem.id)
                .where(LibraryItem.library_id == library_id)
            )
        else:
            query = select(LibraryItem).where(LibraryItem.library_id == library_id)

        # Apply filters
        conditions: list[Any] = []
        if search:
            # Busca en nombre canónico (inglés) y todos los nombres traducidos
            if CatalogItem is not None:
                conditions.append(
                    or_(
                        CatalogItem.canonical_name.ilike(f"%{search}%"),
                        CatalogItem.printed_name_es.ilike(f"%{search}%"),
                        CatalogItem.printed_name_fr.ilike(f"%{search}%"),
                        CatalogItem.printed_name_it.ilike(f"%{search}%"),
                        CatalogItem.printed_name_pt.ilike(f"%{search}%"),
                        CatalogItem.printed_name_de.ilike(f"%{search}%"),
                    )
                )
            else:
                # If no catalog available, skip search filter
                pass
        if condition:
            # Convert string condition to integer for condition filter
            condition_int = card_condition_from_string(condition)
            conditions.append(cast(LibraryItem.condition, Integer) == condition_int)  # Cast to avoid SMALLINT type issues
        if is_foil is not None:
            conditions.append(LibraryItem.is_foil == is_foil)

        # Catalog-based filters (require join)
        if set_code and CatalogItem is not None:
            conditions.append(func.lower(CatalogItem.set_code) == set_code.lower())

        if colors and CatalogItem is not None:
            # Filter by color identity - item must contain ALL specified colors
            # color_identity is stored in attributes->color_identity as JSONB array
            for color in colors:
                conditions.append(CatalogItem.attributes["color_identity"].contains([color]))

        if min_price is not None and CatalogItem is not None:
            conditions.append(
                (CatalogItem.attributes["prices"]["usd"].astext.cast(Float))
                >= min_price
            )

        if max_price is not None and CatalogItem is not None:
            conditions.append(
                (CatalogItem.attributes["prices"]["usd"].astext.cast(Float))
                <= max_price
            )

        if catalog_item_id:
            conditions.append(LibraryItem.catalog_item_id == uuid.UUID(catalog_item_id))
        if location_id:
            conditions.append(LibraryItem.location_id == location_id)
        if is_for_sale is not None:
            conditions.append(LibraryItem.is_for_sale == is_for_sale)

        if conditions:
            query = query.where(and_(*conditions))

        # Get total count
        count_result = await self._session.execute(
            select(text("COUNT(*)")).select_from(query.subquery())
        )
        total = count_result.scalar() or 0

        # Apply pagination and ordering
        query = query.order_by(desc(LibraryItem.created_at))
        query = query.offset((page - 1) * limit).limit(limit)

        result = await self._session.execute(query)
        items = list(result.scalars().all())

        return items, total

    async def get_item_by_id(self, item_id: uuid.UUID) -> LibraryItem | None:
        """Get item by ID.

        Args:
            item_id: Item UUID

        Returns:
            LibraryItem instance or None
        """
        result = await self._session.execute(
            select(LibraryItem).where(LibraryItem.id == item_id)
        )
        return result.scalar_one_or_none()

    async def find_existing_item(
        self,
        library_id: uuid.UUID,
        catalog_item_id: uuid.UUID,
        condition: str,
        language: str,
        is_foil: bool,
        location_id: uuid.UUID | None = None,
        deck_id: uuid.UUID | None = None,
        is_sideboard: bool = False,
    ) -> LibraryItem | None:
        """Find existing item that matches the criteria.

        This finds the "same pile" of cards. Una pila está definida por la
        combinación única de todos sus atributos incluyendo ubicación y mazo.

        Args:
            library_id: Library UUID
            catalog_item_id: Catalog item UUID
            condition: Card condition (string)
            language: Card language
            is_foil: Foil status
            location_id: Location UUID (optional)
            deck_id: Deck UUID (optional)
            is_sideboard: Whether card is in sideboard

        Returns:
            LibraryItem instance or None
        """
        condition_int = card_condition_from_string(condition)
        conditions = [
            LibraryItem.library_id == library_id,
            LibraryItem.catalog_item_id == catalog_item_id,
            cast(LibraryItem.condition, Integer) == condition_int,
            LibraryItem.language == language,
            LibraryItem.is_foil == is_foil,
            LibraryItem.is_sideboard == is_sideboard,
        ]

        if location_id is not None:
            conditions.append(LibraryItem.location_id == location_id)
        else:
            conditions.append(LibraryItem.location_id.is_(None))

        if deck_id is not None:
            conditions.append(LibraryItem.deck_id == deck_id)
        else:
            conditions.append(LibraryItem.deck_id.is_(None))

        result = await self._session.execute(
            select(LibraryItem).where(and_(*conditions))
        )
        return result.scalar_one_or_none()

    async def upsert_item(
        self,
        library_id: uuid.UUID,
        catalog_item_id: uuid.UUID,
        quantity: int,
        condition: str = "near_mint",
        language: str = "en",
        is_foil: bool = False,
        location_id: uuid.UUID | None = None,
        deck_id: uuid.UUID | None = None,
        is_sideboard: bool = False,
        tags: list[str] | None = None,
        notes: str | None = None,
        purchase_price: int | None = None,
        purchase_date: date | None = None,
    ) -> tuple[LibraryItem, bool]:
        """Insert or update a library item.

        Si ya existe un item con los mismos atributos (incluyendo ubicación y mazo),
        incrementa la cantidad. Si no, crea uno nuevo.

        Args:
            library_id: Library UUID
            catalog_item_id: Catalog item UUID
            quantity: Quantity to add
            condition: Card condition
            language: Card language
            is_foil: Foil status
            location_id: Location UUID (optional)
            deck_id: Deck UUID (optional)
            is_sideboard: Whether card is in sideboard
            tags: List of tags (optional)
            notes: User notes (optional)
            purchase_price: Purchase price in cents (optional)
            purchase_date: Purchase date (optional)

        Returns:
            Tuple of (item, was_created)
        """
        existing = await self.find_existing_item(
            library_id=library_id,
            catalog_item_id=catalog_item_id,
            condition=condition,
            language=language,
            is_foil=is_foil,
            location_id=location_id,
            deck_id=deck_id,
            is_sideboard=is_sideboard,
        )

        if existing:
            existing.quantity += quantity
            existing.updated_at = datetime.now(UTC)
            await self._session.flush()
            logger.debug(
                f"Updated item {existing.id}: catalog_item_id={catalog_item_id} "
                f"quantity {existing.quantity}"
            )
            return existing, False
        else:
            condition_int = card_condition_from_string(condition)
            item = LibraryItem(
                library_id=library_id,
                location_id=location_id,
                deck_id=deck_id,
                is_sideboard=is_sideboard,
                catalog_item_id=catalog_item_id,
                quantity=quantity,
                condition=condition_int,
                language=language,
                is_foil=is_foil,
                tags=tags or [],
                notes=notes,
                purchase_price=purchase_price,
                purchase_date=purchase_date,
            )
            self._session.add(item)
            await self._session.flush()
            logger.debug(
                f"Created item {item.id}: catalog_item_id={catalog_item_id} "
                f"quantity {item.quantity}"
            )
            return item, True

    async def update_item(
        self,
        item_id: uuid.UUID,
        **updates: Any,
    ) -> LibraryItem | None:
        """Update item fields.

        Args:
            item_id: Item UUID
            **updates: Fields to update

        Returns:
            Updated LibraryItem or None if not found
        """
        item = await self.get_item_by_id(item_id)
        if item is None:
            return None

        for key, value in updates.items():
            if hasattr(item, key):
                # Skip None values for non-nullable fields (location_id y deck_id pueden ser None para limpiar)
                if value is None and key not in ("location_id", "deck_id"):
                    current_value = getattr(item, key)
                    # Don't set None for non-nullable fields
                    if current_value is not None:
                        continue
                setattr(item, key, value)

        item.updated_at = datetime.now(UTC)
        await self._session.flush()
        return item

    async def delete_item(self, item_id: uuid.UUID) -> bool:
        """Delete item from library.

        Args:
            item_id: Item UUID

        Returns:
            True if deleted, False if not found
        """
        item = await self.get_item_by_id(item_id)
        if item is None:
            return False

        await self._session.delete(item)
        await self._session.flush()
        return True

    async def create_audit_entry(
        self,
        library_item_id: uuid.UUID,
        library_id: uuid.UUID,
        action: str,
        delta: dict,
        actor: str | None = None,
        reason: str | None = None,
        correlation_id: str | None = None,
    ) -> LibraryItemAudit:
        """Create an audit entry for item changes.

        Args:
            library_item_id: Item UUID
            library_id: Library UUID
            action: Action (added, updated, removed)
            delta: Change details (JSON)
            actor: Who made the change
            reason: Reason for change
            correlation_id: Correlation ID

        Returns:
            LibraryItemAudit instance
        """
        audit = LibraryItemAudit(
            library_item_id=library_item_id,
            library_id=library_id,
            action=audit_action_from_string(action),
            delta=delta,
            actor=actor,
            reason=reason,
            correlation_id=correlation_id,
        )
        self._session.add(audit)
        await self._session.flush()
        return audit

    async def get_audit_log(
        self,
        library_id: uuid.UUID,
        limit: int = 100,
    ) -> list[LibraryItemAudit]:
        """Get audit log for a library.

        Args:
            library_id: Library UUID
            limit: Max entries to return

        Returns:
            List of audit entries
        """
        result = await self._session.execute(
            select(LibraryItemAudit)
            .where(LibraryItemAudit.library_id == library_id)
            .order_by(desc(LibraryItemAudit.occurred_at))
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_stats(self, library_id: uuid.UUID) -> dict[str, Any]:
        """Get statistics for a library.

        Args:
            library_id: Library UUID

        Returns:
            Dictionary with stats
        """
        # Total items
        total_result = await self._session.execute(
            select(func.count(LibraryItem.id)).where(LibraryItem.library_id == library_id)
        )
        total_items = total_result.scalar() or 0

        # Total cards (sum of quantities)
        cards_result = await self._session.execute(
            select(func.coalesce(func.sum(LibraryItem.quantity), 0)).where(LibraryItem.library_id == library_id)
        )
        total_cards = cards_result.scalar() or 0

        # Foil count
        foil_result = await self._session.execute(
            select(func.count()).where(and_(LibraryItem.library_id == library_id, LibraryItem.is_foil))
        )
        foil_items = foil_result.scalar() or 0

        # Breakdown por color, tipo y set (requiere join con catalog_item)
        color_breakdown: dict[str, int] = {}
        type_breakdown: dict[str, int] = {}
        set_breakdown: dict[str, int] = {}
        if CatalogItem is not None:
            color_rows = await self._session.execute(
                text("""
                    SELECT
                        jsonb_array_elements_text(ci.attributes->'color_identity') AS color,
                        CAST(SUM(li.quantity) AS INTEGER) AS cnt
                    FROM library_item li
                    JOIN catalog_item ci ON li.catalog_item_id = ci.id
                    WHERE li.library_id = :lib_id
                    GROUP BY color
                    ORDER BY color
                """),
                {"lib_id": str(library_id)},
            )
            color_breakdown = {row.color: row.cnt for row in color_rows.fetchall()}

            type_rows = await self._session.execute(
                text("""
                    SELECT
                        REVERSE(SPLIT_PART(REVERSE(TRIM(SPLIT_PART(ci.type_line, ' \u2014 ', 1))), ' ', 1)) AS main_type,
                        CAST(COUNT(*) AS INTEGER) AS cnt
                    FROM library_item li
                    JOIN catalog_item ci ON li.catalog_item_id = ci.id
                    WHERE li.library_id = :lib_id
                      AND ci.type_line IS NOT NULL
                      AND ci.type_line <> ''
                    GROUP BY main_type
                    ORDER BY cnt DESC
                    LIMIT 10
                """),
                {"lib_id": str(library_id)},
            )
            type_breakdown = {row.main_type: row.cnt for row in type_rows.fetchall()}

            set_rows = await self._session.execute(
                text("""
                    SELECT
                        COALESCE(NULLIF(ci.set_name, ''), ci.set_code) AS set_label,
                        CAST(SUM(li.quantity) AS INTEGER) AS cnt
                    FROM library_item li
                    JOIN catalog_item ci ON li.catalog_item_id = ci.id
                    WHERE li.library_id = :lib_id
                    GROUP BY set_label
                    ORDER BY cnt DESC
                    LIMIT 15
                """),
                {"lib_id": str(library_id)},
            )
            set_breakdown = {row.set_label: row.cnt for row in set_rows.fetchall()}

        timeline_rows = await self._session.execute(
            text("""
                SELECT
                    TO_CHAR(DATE_TRUNC('month', created_at AT TIME ZONE 'UTC'), 'YYYY-MM') AS month,
                    CAST(SUM(quantity) AS INTEGER) AS cards_added
                FROM library_item
                WHERE library_id = :lib_id
                GROUP BY DATE_TRUNC('month', created_at AT TIME ZONE 'UTC')
                ORDER BY DATE_TRUNC('month', created_at AT TIME ZONE 'UTC') ASC
            """),
            {"lib_id": str(library_id)},
        )
        collection_timeline = [
            {"month": row.month, "cards_added": row.cards_added}
            for row in timeline_rows.fetchall()
        ]

        return {
            "total_items": total_items,
            "total_cards": total_cards,
            "foil_items": foil_items,
            "color_breakdown": color_breakdown,
            "type_breakdown": type_breakdown,
            "set_breakdown": set_breakdown,
            "collection_timeline": collection_timeline,
        }

    # Location methods

    async def get_location(self, location_id: uuid.UUID) -> LibraryLocation | None:
        """Get a location by ID.

        Args:
            location_id: Location UUID

        Returns:
            LibraryLocation instance or None
        """
        result = await self._session.execute(
            select(LibraryLocation).where(LibraryLocation.id == location_id)
        )
        return result.scalar_one_or_none()

    async def update_location(
        self,
        location_id: uuid.UUID,
        name: str | None = None,
        description: str | None = None,
        location_type: str | None = None,
    ) -> LibraryLocation | None:
        """Update a location.

        Args:
            location_id: Location UUID
            name: New name (optional)
            description: New description (optional)
            location_type: New location type (optional)

        Returns:
            Updated LibraryLocation or None if not found
        """
        location = await self.get_location(location_id)
        if location is None:
            return None

        if name is not None:
            location.name = name
        if description is not None:
            location.description = description
        if location_type is not None:
            location.location_type = location_type

        await self._session.flush()
        return location

    async def delete_location(self, location_id: uuid.UUID) -> bool:
        """Delete a location if it has no items.

        Args:
            location_id: Location UUID

        Returns:
            True if deleted, False if not found

        Raises:
            ValueError: If location has items
        """
        # First check if location has items
        items_result = await self._session.execute(
            select(func.count(LibraryItem.id)).where(
                LibraryItem.location_id == location_id
            )
        )
        item_count = items_result.scalar() or 0

        if item_count > 0:
            raise ValueError(f"Cannot delete location with {item_count} items")

        # Delete location
        result = await self._session.execute(
            delete(LibraryLocation).where(LibraryLocation.id == location_id)
        )
        await self._session.flush()
        return result.rowcount > 0  # type: ignore[attr-defined,no-any-return]

    async def get_items_count_by_location(
        self, library_id: uuid.UUID
    ) -> dict[uuid.UUID | None, int]:
        """Get item count grouped by location.

        Includes both:
        - Items with location_id directly set (loose cards)
        - Items in decks that have a location_id (cards within decks in this location)

        Args:
            library_id: Library UUID

        Returns:
            Dictionary mapping location_id to item count (includes None for unlocated)
        """
        # Count items with direct location_id
        direct_result = await self._session.execute(
            select(LibraryItem.location_id, func.count(LibraryItem.id))
            .where(LibraryItem.library_id == library_id)
            .where(LibraryItem.location_id.isnot(None))
            .group_by(LibraryItem.location_id)
        )

        counts: dict[uuid.UUID | None, int] = {row[0]: row[1] for row in direct_result}

        # Count items with no location assigned
        unlocated_result = await self._session.execute(
            select(func.count(LibraryItem.id))
            .where(LibraryItem.library_id == library_id)
            .where(LibraryItem.location_id.is_(None))
        )
        unlocated_count = unlocated_result.scalar() or 0
        if unlocated_count > 0:
            counts[None] = unlocated_count

        return counts

    async def get_location_stats(
        self, location_id: uuid.UUID
    ) -> dict[str, int] | None:
        """Get statistics for a specific location.

        Args:
            location_id: Location UUID

        Returns:
            Dictionary with stats or None if location not found
        """
        location = await self.get_location(location_id)
        if location is None:
            return None

        # Total items
        total_result = await self._session.execute(
            select(func.count(LibraryItem.id)).where(
                LibraryItem.location_id == location_id
            )
        )
        total_items = total_result.scalar() or 0

        # Total cards (sum of quantities)
        cards_result = await self._session.execute(
            select(func.coalesce(func.sum(LibraryItem.quantity), 0)).where(
                LibraryItem.location_id == location_id
            )
        )
        total_cards = cards_result.scalar() or 0

        # Foil count
        foil_result = await self._session.execute(
            select(func.count(LibraryItem.id)).where(
                and_(
                    LibraryItem.location_id == location_id,
                    LibraryItem.is_foil,
                )
            )
        )
        foil_items = foil_result.scalar() or 0

        return {
            "total_items": total_items,
            "total_cards": total_cards,
            "foil_items": foil_items,
        }

    async def get_items_by_location(
        self,
        library_id: uuid.UUID,
        location_id: uuid.UUID,
        page: int = 1,
        limit: int = 50,
        search: str | None = None,
        condition: str | None = None,
        is_foil: bool | None = None,
        set_code: str | None = None,
        colors: list[str] | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
    ) -> tuple[list[LibraryItem], int]:
        """Get items from a specific location with pagination and filtering.

        Args:
            library_id: Library UUID
            location_id: Location UUID
            page: Page number (1-indexed)
            limit: Items per page
            search: Search term for card name
            condition: Filter by condition
            is_foil: Filter by foil status
            set_code: Filter by set code (e.g., "dmu", "neo")
            colors: Filter by color identity (e.g., ["U", "B"] for UB cards)
            min_price: Filter by minimum USD price
            max_price: Filter by maximum USD price

        Returns:
            Tuple of (items list, total count)
        """
        # Build base query with optional catalog join for advanced filters
        needs_catalog_join = (
            search is not None
            or set_code is not None
            or colors is not None
            or min_price is not None
            or max_price is not None
        )

        if needs_catalog_join and CatalogItem is not None:
            query = (
                select(LibraryItem)
                .join(CatalogItem, LibraryItem.catalog_item_id == CatalogItem.id)
                .where(
                    and_(
                        LibraryItem.library_id == library_id,
                        LibraryItem.location_id == location_id,
                    )
                )
            )
        else:
            query = select(LibraryItem).where(
                and_(
                    LibraryItem.library_id == library_id,
                    LibraryItem.location_id == location_id,
                )
            )

        # Apply filters
        conditions: list[Any] = []
        if search:
            # Busca en nombre canónico (inglés) y todos los nombres traducidos
            if CatalogItem is not None:
                conditions.append(
                    or_(
                        CatalogItem.canonical_name.ilike(f"%{search}%"),
                        CatalogItem.printed_name_es.ilike(f"%{search}%"),
                        CatalogItem.printed_name_fr.ilike(f"%{search}%"),
                        CatalogItem.printed_name_it.ilike(f"%{search}%"),
                        CatalogItem.printed_name_pt.ilike(f"%{search}%"),
                        CatalogItem.printed_name_de.ilike(f"%{search}%"),
                    )
                )
            else:
                # If no catalog available, skip search filter
                pass
        if condition:
            # Convert string condition to integer for condition filter
            condition_int = card_condition_from_string(condition)
            conditions.append(cast(LibraryItem.condition, Integer) == condition_int)  # Cast to avoid SMALLINT type issues
        if is_foil is not None:
            conditions.append(LibraryItem.is_foil == is_foil)

        # Catalog-based filters (require join)
        if set_code and CatalogItem is not None:
            conditions.append(func.lower(CatalogItem.set_code) == set_code.lower())

        if colors and CatalogItem is not None:
            # Filter by color identity - item must contain ALL specified colors
            for color in colors:
                conditions.append(CatalogItem.attributes["color_identity"].contains([color]))

        if min_price is not None and CatalogItem is not None:
            conditions.append(
                (CatalogItem.attributes["prices"]["usd"].astext.cast(Float))
                >= min_price
            )

        if max_price is not None and CatalogItem is not None:
            conditions.append(
                (CatalogItem.attributes["prices"]["usd"].astext.cast(Float))
                <= max_price
            )

        if conditions:
            query = query.where(and_(*conditions))

        # Get total count
        count_result = await self._session.execute(
            select(text("COUNT(*)")).select_from(query.subquery())
        )
        total = count_result.scalar() or 0

        # Apply pagination and ordering
        query = query.order_by(desc(LibraryItem.created_at))
        query = query.offset((page - 1) * limit).limit(limit)

        result = await self._session.execute(query)
        items = list(result.scalars().all())

        return items, total

    # ========================================
    # Deck methods
    # ========================================

    async def create_deck(
        self,
        tenant_id: uuid.UUID,
        user_id: str,
        name: str,
        game_id: uuid.UUID,
        format_id: uuid.UUID | None = None,
        description: str | None = None,
        location_id: uuid.UUID | None = None,
        commander_id: uuid.UUID | None = None,
    ) -> Deck:
        """Create a new deck.

        Args:
            tenant_id: Tenant UUID
            user_id: User identifier
            name: Deck name
            game_id: Game UUID (MTG, Pokémon, etc.)
            format_id: Format UUID (Standard, Modern, etc.)
            description: Optional description
            location_id: Optional location where deck is stored
            commander_id: Optional commander card ID (for Commander format)

        Returns:
            Created Deck instance
        """
        deck = Deck(
            tenant_id=tenant_id,
            user_id=user_id,
            name=name,
            game_id=game_id,
            format_id=format_id,
            description=description,
            location_id=location_id,
            commander_id=commander_id,
        )
        self._session.add(deck)
        await self._session.flush()
        logger.info(f"Created deck {deck.id} for {tenant_id}:{user_id}")
        return deck

    async def get_deck(self, deck_id: uuid.UUID) -> Deck | None:
        """Get a deck by ID.

        Args:
            deck_id: Deck UUID

        Returns:
            Deck instance with card_count calculated from actual items, or None
        """
        # Subquery: card_count desde DeckCard (lista abstracta del mazo)
        card_count_subquery = (
            select(
                DeckCard.deck_id,
                func.coalesce(func.sum(DeckCard.quantity), 0).label("actual_card_count")
            )
            .where(DeckCard.deck_id == deck_id)
            .group_by(DeckCard.deck_id)
            .subquery()
        )

        result = await self._session.execute(
            select(Deck, func.coalesce(card_count_subquery.c.actual_card_count, 0).label("actual_card_count"))
            .outerjoin(card_count_subquery, Deck.id == card_count_subquery.c.deck_id)
            .where(Deck.id == deck_id)
        )

        row = result.first()
        if row is None:
            return None

        deck: Deck = row[0]
        actual_count = row[1]
        deck.card_count = actual_count
        return deck

    async def get_decks_by_user(
        self,
        tenant_id: uuid.UUID,
        user_id: str,
        game_id: uuid.UUID | None = None,
        format_id: uuid.UUID | None = None,
        location_id: uuid.UUID | None = None,
        is_archived: bool | None = False,
        include_archived: bool = False,
        is_visible: bool | None = None,
    ) -> list[Deck]:
        """Get all decks for a user with optional filters.

        Args:
            tenant_id: Tenant UUID
            user_id: User identifier
            game_id: Filter by game
            format_id: Filter by format
            location_id: Filter by location/container
            is_archived: Filter by archived status
            include_archived: If True, include archived decks
            is_visible: Filter by visibility (None = no filter)

        Returns:
            List of Deck instances with card_count calculated from actual items
        """
        conditions = [
            Deck.tenant_id == tenant_id,
            Deck.user_id == user_id,
        ]

        if game_id is not None:
            conditions.append(Deck.game_id == game_id)
        if format_id is not None:
            conditions.append(Deck.format_id == format_id)
        if location_id is not None:
            conditions.append(Deck.location_id == location_id)
            logger.info(f"Filtering decks by location_id={location_id}")
        if not include_archived and is_archived is not None:
            conditions.append(Deck.is_archived == is_archived)
        if is_visible is not None:
            conditions.append(Deck.is_visible == is_visible)

        # Subquery: card_count desde DeckCard (lista abstracta del mazo)
        card_count_subquery = (
            select(
                DeckCard.deck_id,
                func.coalesce(func.sum(DeckCard.quantity), 0).label("actual_card_count")
            )
            .group_by(DeckCard.deck_id)
            .subquery()
        )

        # Query with left join to get card counts
        result = await self._session.execute(
            select(Deck, func.coalesce(card_count_subquery.c.actual_card_count, 0).label("actual_card_count"))
            .outerjoin(card_count_subquery, Deck.id == card_count_subquery.c.deck_id)
            .where(and_(*conditions))
            .order_by(desc(Deck.updated_at))
        )

        # Update card_count on each deck object with the calculated value
        decks = []
        for row in result:
            deck = row[0]
            actual_count = row[1]
            # Update the denormalized field with actual count
            deck.card_count = actual_count
            decks.append(deck)

        return decks

    async def update_deck(
        self,
        deck_id: uuid.UUID,
        name: str | None | type(Ellipsis) = ...,  # type: ignore[valid-type,assignment]
        description: str | None | type(Ellipsis) = ...,  # type: ignore[valid-type,assignment]
        location_id: uuid.UUID | None | type(Ellipsis) = ...,  # type: ignore[valid-type,assignment]
        format_id: uuid.UUID | None | type(Ellipsis) = ...,  # type: ignore[valid-type,assignment]
        is_archived: bool | None | type(Ellipsis) = ...,  # type: ignore[valid-type,assignment]
        is_visible: bool | None | type(Ellipsis) = ...,  # type: ignore[valid-type,assignment]
        commander_id: uuid.UUID | None | type(Ellipsis) = ...,  # type: ignore[valid-type,assignment]
    ) -> Deck | None:
        """Update a deck.

        Args:
            deck_id: Deck UUID
            name: New name (Ellipsis to not change)
            description: New description (None to unset, Ellipsis to not change)
            location_id: New location (None to unset, Ellipsis to not change)
            format_id: New format (None to unset, Ellipsis to not change)
            is_archived: Archive/unarchive (Ellipsis to not change, None is ignored)
            commander_id: Commander card ID (None to unset, Ellipsis to not change)

        Returns:
            Updated Deck or None if not found
        """
        logger.info(f"update_deck called: deck_id={deck_id}, commander_id={'ELLIPSIS' if commander_id is ... else commander_id}")

        deck = await self.get_deck(deck_id)
        if deck is None:
            return None

        if name is not ... and name is not None:
            deck.name = name
        if description is not ...:
            deck.description = description  # Can be set to None
        if location_id is not ...:
            deck.location_id = location_id  # type: ignore[assignment]  # Can be set to None
        if format_id is not ...:
            deck.format_id = format_id  # type: ignore[assignment]  # Can be set to None
        if is_archived is not ... and is_archived is not None:
            deck.is_archived = is_archived
        if is_visible is not ... and is_visible is not None:
            deck.is_visible = is_visible
        if commander_id is not ...:
            logger.info(f"Setting commander_id to: {commander_id}")
            deck.commander_id = commander_id  # type: ignore[assignment]  # Can be set to None

        await self._session.flush()
        return deck

    async def delete_deck(self, deck_id: uuid.UUID) -> bool:
        """Delete a deck.

        Note: This will set deck_id to NULL on all library_items in this deck
        due to ON DELETE SET NULL.

        Args:
            deck_id: Deck UUID

        Returns:
            True if deleted, False if not found
        """
        result = await self._session.execute(
            delete(Deck).where(Deck.id == deck_id)
        )
        await self._session.flush()
        return result.rowcount > 0  # type: ignore[attr-defined,no-any-return]

    async def get_deck_items(
        self,
        deck_id: uuid.UUID,
        page: int = 1,
        limit: int = 50,
    ) -> tuple[list[DeckCard], int]:
        """Get all cards in a deck (DeckCard — lista abstracta).

        Args:
            deck_id: Deck UUID
            page: Page number
            limit: Items per page

        Returns:
            Tuple of (deck_cards, total count)
        """
        # Count query
        count_result = await self._session.execute(
            select(func.count(DeckCard.id)).where(DeckCard.deck_id == deck_id)
        )
        total = count_result.scalar() or 0

        # DeckCard query
        query = (
            select(DeckCard)
            .where(DeckCard.deck_id == deck_id)
            .order_by(DeckCard.is_sideboard, desc(DeckCard.created_at))
        )

        query = query.offset((page - 1) * limit).limit(limit)
        result = await self._session.execute(query)
        items = list(result.scalars().all())

        return items, total

    async def get_deck_stats(self, deck_id: uuid.UUID) -> dict[str, Any] | None:
        """Get statistics for a deck.

        Args:
            deck_id: Deck UUID

        Returns:
            Dictionary with stats or None if deck not found
        """
        deck = await self.get_deck(deck_id)
        if deck is None:
            return None

        # Contar DeckCards (lista abstracta del mazo)
        result = await self._session.execute(
            select(
                func.count(DeckCard.id).label("item_count"),
                func.coalesce(func.sum(DeckCard.quantity), 0).label("card_count"),
            ).where(DeckCard.deck_id == deck_id)
        )
        row = result.one()

        return {
            "deck_id": str(deck_id),
            "name": deck.name,
            "card_count": row.card_count,
            "actual_card_count": row.card_count,
            "item_count": row.item_count,
            "location_id": str(deck.location_id) if deck.location_id else None,
            "is_archived": deck.is_archived,
        }

    async def get_collection_availability(
        self,
        library_id: uuid.UUID,
        exclude_deck_id: uuid.UUID | None = None,
    ) -> dict[str, dict]:
        """Obtiene disponibilidad de cartas en la colección.

        Calcula cuántas copias de cada carta tiene el usuario en su inventario.
        Después de eliminar deck_id de library_item, todas las cartas del inventario
        se consideran disponibles (sin asignación a mazo).

        Args:
            library_id: Library UUID
            exclude_deck_id: Ignorado (mantenido por compatibilidad de firma)

        Returns:
            {catalog_item_id: {
                "total": 5,
                "available": 5,
                "in_decks": []
            }}
        """
        # Todas las cartas del inventario son "disponibles" (sin deck assignment)
        result_rows = await self._session.execute(
            select(
                LibraryItem.catalog_item_id,
                func.coalesce(func.sum(LibraryItem.quantity), 0).label("total")
            )
            .where(LibraryItem.library_id == library_id)
            .group_by(LibraryItem.catalog_item_id)
        )

        return {
            str(row[0]): {
                "total": row[1],
                "available": row[1],
                "in_decks": [],
            }
            for row in result_rows
        }

    # ========================================================================
    # DeckCard — lista abstracta del mazo (desacoplada del inventario físico)
    # ========================================================================

    async def create_deck_card(
        self,
        deck_id: uuid.UUID,
        catalog_item_id: uuid.UUID,
        quantity: int = 1,
        is_sideboard: bool = False,
        preferred_print_id: uuid.UUID | None = None,
    ) -> DeckCard:
        """Agregar una carta al mazo (upsert por cantidad).

        Si ya existe un DeckCard con el mismo catalog_item_id e is_sideboard,
        incrementa la quantity en lugar de crear un duplicado.
        """
        existing_result = await self._session.execute(
            select(DeckCard).where(
                DeckCard.deck_id == deck_id,
                DeckCard.catalog_item_id == catalog_item_id,
                DeckCard.is_sideboard == is_sideboard,
            )
        )
        existing = existing_result.scalar_one_or_none()

        if existing is not None:
            existing.quantity = min(99, existing.quantity + quantity)
            if preferred_print_id is not None:
                existing.preferred_print_id = preferred_print_id
            await self._session.flush()
            return existing

        deck_card = DeckCard(
            deck_id=deck_id,
            catalog_item_id=catalog_item_id,
            quantity=quantity,
            is_sideboard=is_sideboard,
            preferred_print_id=preferred_print_id,
        )
        self._session.add(deck_card)
        await self._session.flush()
        return deck_card

    async def get_deck_card(self, deck_card_id: uuid.UUID) -> DeckCard | None:
        """Obtener un DeckCard por ID."""
        result = await self._session.execute(
            select(DeckCard).where(DeckCard.id == deck_card_id)
        )
        return result.scalar_one_or_none()

    async def get_deck_cards(
        self,
        deck_id: uuid.UUID,
        library_id: uuid.UUID,
        is_sideboard: bool | None = None,
        only_proxies: bool = False,
        page: int = 1,
        limit: int = 100,
    ) -> tuple[list[dict], int, int, int]:
        """Listar cartas del mazo con owned_count y proxy_count calculados.

        Calcula owned_count como LibraryItems del usuario con el mismo canonical_name.
        Todas las cartas del inventario se consideran disponibles.

        Returns:
            Tupla de (items, total, total_owned, total_proxies)
        """
        if CatalogItem is None:
            return [], 0, 0, 0

        from sqlalchemy.orm import aliased

        # Cartas en el inventario del usuario, agrupadas por canonical_name
        owned_subq = (
            select(
                CatalogItem.canonical_name.label("canonical_name"),
                func.coalesce(func.sum(LibraryItem.quantity), 0).label("total"),
            )
            .join(CatalogItem, LibraryItem.catalog_item_id == CatalogItem.id)
            .where(LibraryItem.library_id == library_id)
            .group_by(CatalogItem.canonical_name)
            .subquery()
        )

        main_ci = aliased(CatalogItem)
        preferred_ci = aliased(CatalogItem)

        owned_count_expr = func.coalesce(owned_subq.c.total, 0)
        proxy_count_expr = func.greatest(0, DeckCard.quantity - owned_count_expr)

        base_query = (
            select(
                DeckCard,
                main_ci.canonical_name.label("card_name"),
                main_ci.type_line.label("type_line"),
                main_ci.mana_cost.label("mana_cost"),
                main_ci.cmc.label("cmc"),
                main_ci.image_uri.label("image_uri"),
                func.coalesce(preferred_ci.image_uri, main_ci.image_uri).label("proxy_image_uri"),
                owned_count_expr.label("owned_count"),
                proxy_count_expr.label("proxy_count"),
            )
            .join(main_ci, DeckCard.catalog_item_id == main_ci.id)
            .outerjoin(preferred_ci, DeckCard.preferred_print_id == preferred_ci.id)
            .outerjoin(owned_subq, owned_subq.c.canonical_name == main_ci.canonical_name)
            .where(DeckCard.deck_id == deck_id)
        )

        if is_sideboard is not None:
            base_query = base_query.where(DeckCard.is_sideboard == is_sideboard)
        if only_proxies:
            base_query = base_query.where(proxy_count_expr > 0)

        count_result = await self._session.execute(
            select(func.count()).select_from(base_query.subquery())
        )
        total = count_result.scalar() or 0

        rows = await self._session.execute(
            base_query.order_by(main_ci.canonical_name).offset((page - 1) * limit).limit(limit)
        )

        items = []
        total_owned = 0
        total_proxies = 0

        for row in rows:
            dc = row.DeckCard
            owned = int(row.owned_count)
            proxies = int(row.proxy_count)
            total_owned += owned
            total_proxies += proxies
            items.append({
                "id": str(dc.id),
                "deck_id": str(dc.deck_id),
                "catalog_item_id": str(dc.catalog_item_id),
                "preferred_print_id": str(dc.preferred_print_id) if dc.preferred_print_id else None,
                "quantity": dc.quantity,
                "is_sideboard": dc.is_sideboard,
                "card_name": row.card_name or "",
                "type_line": row.type_line,
                "mana_cost": row.mana_cost,
                "cmc": float(row.cmc) if row.cmc is not None else None,
                "image_uri": row.image_uri,
                "proxy_image_uri": row.proxy_image_uri,
                "owned_count": owned,
                "proxy_count": proxies,
                "created_at": dc.created_at.isoformat() if dc.created_at else "",
                "updated_at": dc.updated_at.isoformat() if dc.updated_at else "",
            })

        return items, total, total_owned, total_proxies

    async def update_deck_card(
        self,
        deck_card_id: uuid.UUID,
        quantity: int | None = None,
        preferred_print_id: uuid.UUID | None = None,
        clear_preferred_print: bool = False,
    ) -> DeckCard | None:
        """Actualizar cantidad o arte preferido de un DeckCard.

        Args:
            deck_card_id: UUID del DeckCard
            quantity: Nueva cantidad (None = no cambiar)
            preferred_print_id: Nueva versión preferida (None = no cambiar)
            clear_preferred_print: Si True, elimina preferred_print_id

        Returns:
            DeckCard actualizado o None si no existe
        """
        deck_card = await self.get_deck_card(deck_card_id)
        if deck_card is None:
            return None

        if quantity is not None:
            deck_card.quantity = max(1, min(99, quantity))

        if clear_preferred_print:
            deck_card.preferred_print_id = None
        elif preferred_print_id is not None:
            deck_card.preferred_print_id = preferred_print_id

        await self._session.flush()
        return deck_card

    async def delete_deck_card(self, deck_card_id: uuid.UUID) -> bool:
        """Eliminar un DeckCard del mazo.

        Returns:
            True si se eliminó, False si no existía
        """
        result = await self._session.execute(
            delete(DeckCard).where(DeckCard.id == deck_card_id)
        )
        return result.rowcount > 0  # type: ignore[attr-defined,no-any-return]

    # ========================================
    # Game helpers
    # ========================================

    async def get_game_code(self, game_id: uuid.UUID) -> str | None:
        """Retorna el code de un juego dado su UUID."""
        if Game is None:
            return None
        result = await self._session.execute(
            select(Game.code).where(Game.id == game_id)
        )
        return result.scalar_one_or_none()

    async def get_game_codes(self, game_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        """Retorna un mapa game_id → code para un conjunto de IDs (evita N+1)."""
        if Game is None or not game_ids:
            return {}
        result = await self._session.execute(
            select(Game.id, Game.code).where(Game.id.in_(game_ids))
        )
        return {row.id: row.code for row in result.all()}
