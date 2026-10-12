"""FastAPI routes for Library Service."""

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from library_service.api.deck_routes import _verify_deck_ownership
from library_service.api.dependencies import DbSession, TenantId, UserId
from library_service.api.schemas import (
    ItemLocationResponse,
    ItemLocationUpdate,
    LocationCreate,
    LocationListResponse,
    LocationResponse,
    LocationStatsResponse,
    LocationUpdate,
    LocationWithStats,
)
from library_service.db.models import (
    audit_action_from_string,
    audit_action_to_string,
    card_condition_from_string,
    card_condition_to_string,
)
from library_service.db.repository import LibraryRepository
from mtcg_events.types import CardCondition

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/library", tags=["library"])


# Request/Response Models
class LibraryItemResponse(BaseModel):
    """Library item response."""

    id: uuid.UUID
    catalog_item_id: uuid.UUID
    catalog_card_id: str  # Same as catalog_item_id but as string for BFF compatibility
    card_name: str  # Card name from catalog_item join
    set_name: str | None = None  # Set name from catalog_item (e.g. "Innistrad")
    artist: str | None = None  # Artist name from catalog_item attributes
    image_uri: str | None = None  # Card image URL from catalog_item join
    quantity: int
    condition: str  # Converted from integer enum to string for API compatibility
    language: str
    is_foil: bool
    tags: list[str]
    notes: str | None
    location_id: uuid.UUID | None = None
    location_name: str | None = None
    deck_id: uuid.UUID | None = None
    deck_name: str | None = None
    is_sideboard: bool = False
    is_for_sale: bool = False
    created_at: str
    updated_at: str

    model_config = ConfigDict(from_attributes=True)


class CardInfo(BaseModel):
    """Card information."""

    name: str
    set_code: str | None = None
    set_name: str | None = None
    image_uri: str | None = None


class LibraryItemWithCard(LibraryItemResponse):
    """Library item with card details."""

    card: CardInfo | None = None


class LibraryListResponse(BaseModel):
    """Library list response."""

    items: list[LibraryItemResponse]
    total: int
    page: int
    limit: int


class CreateItemRequest(BaseModel):
    """Request to create a new library item."""

    catalog_card_id: str = Field(..., description="Catalog card ID")
    quantity: int = Field(..., ge=1, description="Quantity to add")
    condition: CardCondition = Field(default=CardCondition.NEAR_MINT, description="Card condition")
    language: str = Field(default="en", description="Card language")
    is_foil: bool = Field(default=False, description="Foil status")
    location_id: uuid.UUID | None = Field(None, description="Location UUID (optional)")
    deck_id: uuid.UUID | None = Field(None, description="Deck UUID (optional, mutually exclusive with location_id)")
    is_sideboard: bool = Field(False, description="Whether card is in sideboard")


class UpdateItemRequest(BaseModel):
    """Request to update a library item."""

    quantity: int | None = Field(None, ge=0, description="New quantity")
    condition: CardCondition | None = Field(None, description="New condition")
    language: str | None = Field(None, description="New language")
    is_foil: bool | None = Field(None, description="New foil status")
    location_id: uuid.UUID | None = Field(None, description="New location ID (null to unlocate)")
    deck_id: uuid.UUID | None = Field(None, description="New deck ID (null to remove from deck)")
    is_sideboard: bool | None = Field(None, description="New sideboard status")
    is_for_sale: bool | None = Field(None, description="Mark card as for sale")
    catalog_item_id: uuid.UUID | None = Field(None, description="Change the edition (catalog_item_id of same card)")


class LibraryStatsResponse(BaseModel):
    """Library statistics response."""

    total_items: int
    total_cards: int
    foil_items: int


# Routes
@router.get("", response_model=LibraryListResponse)
async def list_library(
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=100, description="Items per page"),
    search: str | None = Query(None, description="Search term for card name"),
    condition: CardCondition | None = Query(None, description="Filter by condition"),
    is_foil: bool | None = Query(None, description="Filter by foil status"),
    set_code: str | None = Query(None, description="Filter by set code (e.g., dmu, neo)"),
    colors: str | None = Query(None, description="Filter by colors, comma-separated (e.g., U,B for UB cards)"),
    min_price: float | None = Query(None, ge=0, description="Filter by minimum USD price"),
    max_price: float | None = Query(None, ge=0, description="Filter by maximum USD price"),
    catalog_card_id: str | None = Query(None, description="Filter by catalog card ID (exact match)"),
    location_id: uuid.UUID | None = Query(None, description="Filter by location UUID"),
    is_for_sale: bool | None = Query(None, description="Filter by for-sale status"),
) -> LibraryListResponse:
    """List items in the user's library.

    Supports pagination and filtering by various criteria.

    Advanced filters (set_code, colors, price) require catalog data.
    """
    repo = LibraryRepository(session)

    # Parse colors from comma-separated string
    colors_list = None
    if colors:
        colors_list = [c.strip().upper() for c in colors.split(",") if c.strip()]
        # Validate colors
        valid_colors = {"W", "U", "B", "R", "G", "C"}
        for color in colors_list:
            if color not in valid_colors:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid color '{color}'. Valid colors: W, U, B, R, G, C",
                )

    # Get or create library
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Get items with filters
    items, total = await repo.get_items(
        library_id=library.id,
        page=page,
        limit=limit,
        search=search,
        condition=condition.value if condition else None,
        is_foil=is_foil,
        set_code=set_code,
        colors=colors_list,
        min_price=min_price,
        max_price=max_price,
        catalog_item_id=catalog_card_id,
        location_id=location_id,
        is_for_sale=is_for_sale,
    )

    # Fetch card names from catalog_item in bulk
    from sqlalchemy import select

    from library_service.db.models import LibraryLocation
    from mtcg_common.db.catalog import CatalogItem

    # Collect all catalog_item_ids
    catalog_ids = {item.catalog_item_id for item in items}

    # Fetch all names, set names, artists and image URIs in a single query
    card_names: dict[uuid.UUID, str] = {}
    card_set_names: dict[uuid.UUID, str | None] = {}
    card_artists: dict[uuid.UUID, str | None] = {}
    card_images: dict[uuid.UUID, str | None] = {}
    if catalog_ids:
        card_stmt = select(
            CatalogItem.id,
            CatalogItem.canonical_name,
            CatalogItem.set_name,
            CatalogItem.image_uri,
            CatalogItem.attributes["artist"].astext.label("artist"),
        ).where(CatalogItem.id.in_(catalog_ids))
        card_result = await session.execute(card_stmt)
        for row in card_result:
            card_names[row[0]] = row[1]
            card_set_names[row[0]] = row[2]
            card_artists[row[0]] = row[4]
            card_images[row[0]] = row[3]

    # Collect all location_ids and fetch location names in bulk
    location_ids = {item.location_id for item in items if item.location_id}
    location_names: dict[uuid.UUID, str] = {}
    if location_ids:
        location_stmt = select(LibraryLocation.id, LibraryLocation.name).where(
            LibraryLocation.id.in_(location_ids)
        )
        location_result = await session.execute(location_stmt)
        location_names = {row[0]: row[1] for row in location_result}

    # Bulk fetch deck names
    deck_ids = {item.deck_id for item in items if item.deck_id}
    deck_names: dict[uuid.UUID, str] = {}
    if deck_ids:
        from library_service.db.models import Deck
        deck_stmt = select(Deck.id, Deck.name).where(Deck.id.in_(deck_ids))
        deck_result = await session.execute(deck_stmt)
        deck_names = {row[0]: row[1] for row in deck_result}

    return LibraryListResponse(
        items=[
            LibraryItemResponse(
                id=item.id,
                catalog_item_id=item.catalog_item_id,
                catalog_card_id=str(item.catalog_item_id),
                card_name=card_names.get(item.catalog_item_id, "Unknown Card"),
                set_name=card_set_names.get(item.catalog_item_id),
                artist=card_artists.get(item.catalog_item_id),
                image_uri=card_images.get(item.catalog_item_id),
                quantity=item.quantity,
                condition=card_condition_to_string(item.condition),
                language=item.language,
                is_foil=item.is_foil,
                tags=item.tags or [],
                notes=item.notes,
                location_id=item.location_id,
                location_name=location_names.get(item.location_id) if item.location_id else None,
                deck_id=item.deck_id,
                deck_name=deck_names.get(item.deck_id) if item.deck_id else None,
                is_sideboard=item.is_sideboard,
                is_for_sale=item.is_for_sale,
                created_at=item.created_at.isoformat() if item.created_at else "",
                updated_at=item.updated_at.isoformat() if item.updated_at else "",
            )
            for item in items
        ],
        total=total,
        page=page,
        limit=limit,
    )


class CanonicalNamesRequest(BaseModel):
    """Request to get library items by canonical names (for semantic search)."""

    canonical_names: list[str] = Field(..., min_length=1, description="List of canonical card names")


@router.post("/items/by-canonical-names")
async def get_items_by_canonical_names(
    request: CanonicalNamesRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> dict:
    """Get user's library items filtered by a list of canonical names.

    Used by semantic search to find which cards from vector search
    results the user actually owns. Returns all printings grouped
    by canonical_name.
    """
    from sqlalchemy import select

    from library_service.db.models import LibraryItem, LibraryLocation
    from mtcg_common.db.catalog import CatalogItem

    # Get or create library to get library_id
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Query: library items for this user where canonical_name is in the list
    stmt = (
        select(
            LibraryItem,
            CatalogItem.canonical_name,
            CatalogItem.set_code,
            CatalogItem.set_name,
            CatalogItem.collector_number,
            CatalogItem.rarity,
            CatalogItem.image_uri,
        )
        .join(CatalogItem, LibraryItem.catalog_item_id == CatalogItem.id)
        .where(
            LibraryItem.library_id == library.id,
            CatalogItem.canonical_name.in_(request.canonical_names),
        )
        .order_by(CatalogItem.canonical_name, LibraryItem.created_at)
    )

    result = await session.execute(stmt)
    rows = result.all()

    # Collect location ids for bulk name lookup
    location_ids = {row[0].location_id for row in rows if row[0].location_id}
    location_names: dict = {}

    if location_ids:
        loc_stmt = select(LibraryLocation.id, LibraryLocation.name).where(
            LibraryLocation.id.in_(location_ids)
        )
        loc_result = await session.execute(loc_stmt)
        location_names = {r[0]: r[1] for r in loc_result}

    items_data = []
    for item, canonical_name, set_code, set_name, collector_number, rarity, image_uri in rows:
        items_data.append({
            "id": str(item.id),
            "catalog_card_id": str(item.catalog_item_id),
            "canonical_name": canonical_name,
            "set_code": set_code,
            "set_name": set_name,
            "collector_number": collector_number,
            "rarity": rarity,
            "quantity": item.quantity,
            "condition": card_condition_to_string(item.condition),
            "is_foil": item.is_foil,
            "location_id": str(item.location_id) if item.location_id else None,
            "location_name": location_names.get(item.location_id) if item.location_id else None,
            "image_uri": image_uri,
            "created_at": item.created_at.isoformat() if item.created_at else "",
            "updated_at": item.updated_at.isoformat() if item.updated_at else "",
        })

    return {"items": items_data}


@router.get("/items/catalog-ids")
async def get_catalog_ids(
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> dict:
    """Get distinct catalog_item_ids from the user's library.

    Lightweight endpoint for semantic search: returns only the UUIDs
    of catalog items the user owns, without any card metadata.
    """
    from sqlalchemy import select

    from library_service.db.models import LibraryItem

    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    stmt = (
        select(LibraryItem.catalog_item_id)
        .where(LibraryItem.library_id == library.id)
        .distinct()
    )
    result = await session.execute(stmt)
    ids = [str(row[0]) for row in result.all()]

    return {"catalog_item_ids": ids}


@router.get("/stats", response_model=LibraryStatsResponse)
async def get_library_stats(
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LibraryStatsResponse:
    """Get statistics for the user's library."""
    repo = LibraryRepository(session)

    # Get or create library
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Get stats
    stats = await repo.get_stats(library.id)

    return LibraryStatsResponse(**stats)


class AuditLogEntryResponse(BaseModel):
    """Single audit log entry."""

    id: uuid.UUID
    library_item_id: uuid.UUID
    action: str  # "added", "updated", "removed"
    delta: dict
    actor: str | None = None
    reason: str | None = None
    correlation_id: str | None = None
    occurred_at: str


class AuditLogResponse(BaseModel):
    """Paginated audit log response."""

    entries: list[AuditLogEntryResponse]
    total: int
    limit: int


@router.get("/audit", response_model=AuditLogResponse)
async def get_audit_log(
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    limit: int = Query(20, ge=1, le=100, description="Max entries to return"),
    action: str | None = Query(None, description="Filter by action: added, updated, removed"),
) -> AuditLogResponse:
    """Get audit log for the user's library.

    Returns the most recent changes to the collection.
    """
    repo = LibraryRepository(session)

    # Get or create library
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Get audit log
    entries = await repo.get_audit_log(library_id=library.id, limit=limit)

    # Filtrar por acción si se solicita
    if action:
        action_int = audit_action_from_string(action)
        entries = [e for e in entries if e.action == action_int]

    return AuditLogResponse(
        entries=[
            AuditLogEntryResponse(
                id=e.id,
                library_item_id=e.library_item_id,
                action=audit_action_to_string(e.action),
                delta=e.delta,
                actor=e.actor,
                reason=e.reason,
                correlation_id=e.correlation_id,
                occurred_at=e.occurred_at.isoformat() if e.occurred_at else "",
            )
            for e in entries
        ],
        total=len(entries),
        limit=limit,
    )


@router.post("/items", response_model=LibraryItemResponse, status_code=status.HTTP_201_CREATED)
async def create_item(
    request: CreateItemRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LibraryItemResponse:
    """Add a new item to the library.

    This creates a manual entry (not from catalog resolution).
    """
    repo = LibraryRepository(session)

    # El mazo se valida antes de escribir nada (mismo check que add_deck_card)
    if request.deck_id is not None:
        await _verify_deck_ownership(repo, request.deck_id, tenant_id, user_id)

    # Get or create library
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Resolve catalog_item_id: use directly if valid UUID, else derive via UUID v5
    try:
        catalog_item_id = uuid.UUID(request.catalog_card_id)
    except ValueError:
        catalog_item_id = uuid.uuid5(uuid.NAMESPACE_DNS, request.catalog_card_id)

    # Create item
    item, was_created = await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=catalog_item_id,
        quantity=request.quantity,
        condition=request.condition.value,
        language=request.language,
        is_foil=request.is_foil,
        location_id=request.location_id,
        deck_id=request.deck_id,
        is_sideboard=request.is_sideboard,
    )

    # Create audit entry
    await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=library.id,
        action="added",
        delta={
            "quantity": request.quantity,
            "catalog_item_id": str(catalog_item_id),
            "catalog_card_id": request.catalog_card_id,
        },
        actor="api",
    )

    # library_item.deck_id es ubicacion fisica; deck_card es la decklist
    # abstracta que lee la vista del mazo: sincronizarla en la misma transaccion
    if request.deck_id is not None:
        await repo.create_deck_card(
            deck_id=request.deck_id,
            catalog_item_id=catalog_item_id,
            quantity=request.quantity,
            is_sideboard=request.is_sideboard,
        )

    await session.commit()

    logger.info(f"Created item {item.id} via API: {request.catalog_card_id}")

    # Fetch card name from catalog_item and location name
    from sqlalchemy import select

    from library_service.db.models import LibraryLocation
    from mtcg_common.db.catalog import CatalogItem

    card_stmt = select(
        CatalogItem.canonical_name,
        CatalogItem.image_uri,
        CatalogItem.set_name,
        CatalogItem.attributes["artist"].astext.label("artist"),
    ).where(CatalogItem.id == catalog_item_id)
    card_result = await session.execute(card_stmt)
    card_row = card_result.first()
    card_name = card_row[0] if card_row else "Unknown Card"
    image_uri = card_row[1] if card_row else None
    card_set_name = card_row[2] if card_row else None
    card_artist = card_row[3] if card_row else None

    # Fetch location name if location_id is set
    location_name = None
    if item.location_id:
        location_stmt = select(LibraryLocation.name).where(LibraryLocation.id == item.location_id)
        location_result = await session.execute(location_stmt)
        location_name = location_result.scalar_one_or_none()

    # Fetch deck name if deck_id is set
    deck_name = None
    if item.deck_id:
        from library_service.db.models import Deck
        deck_stmt = select(Deck.name).where(Deck.id == item.deck_id)
        deck_result = await session.execute(deck_stmt)
        deck_name = deck_result.scalar_one_or_none()

    return LibraryItemResponse(
        id=item.id,
        catalog_item_id=item.catalog_item_id,
        catalog_card_id=str(item.catalog_item_id),
        card_name=card_name,
        set_name=card_set_name,
        artist=card_artist,
        image_uri=image_uri,
        quantity=item.quantity,
        condition=card_condition_to_string(item.condition),
        language=item.language,
        is_foil=item.is_foil,
        tags=item.tags or [],
        notes=item.notes,
        location_id=item.location_id,
        location_name=location_name,
        deck_id=item.deck_id,
        deck_name=deck_name,
        is_sideboard=item.is_sideboard,
        is_for_sale=item.is_for_sale,
        created_at=item.created_at.isoformat() if item.created_at else "",
        updated_at=item.updated_at.isoformat() if item.updated_at else "",
    )


@router.get("/items/{item_id}", response_model=LibraryItemResponse)
async def get_item(
    item_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LibraryItemResponse:
    """Get a specific item from the library."""
    repo = LibraryRepository(session)

    # Verify library ownership
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Get item
    item = await repo.get_item_by_id(item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item {item_id} not found",
        )

    # Verify ownership
    if item.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Item does not belong to this library",
        )

    # Fetch card name from catalog_item and location name
    from sqlalchemy import select

    from library_service.db.models import LibraryLocation
    from mtcg_common.db.catalog import CatalogItem

    card_stmt = select(
        CatalogItem.canonical_name,
        CatalogItem.image_uri,
        CatalogItem.set_name,
        CatalogItem.attributes["artist"].astext.label("artist"),
    ).where(CatalogItem.id == item.catalog_item_id)
    card_result = await session.execute(card_stmt)
    card_row = card_result.first()
    card_name = card_row[0] if card_row else "Unknown Card"
    image_uri = card_row[1] if card_row else None
    card_set_name = card_row[2] if card_row else None
    card_artist = card_row[3] if card_row else None

    # Fetch location name if location_id is set
    location_name = None
    if item.location_id:
        location_stmt = select(LibraryLocation.name).where(LibraryLocation.id == item.location_id)
        location_result = await session.execute(location_stmt)
        location_name = location_result.scalar_one_or_none()

    # Fetch deck name if deck_id is set
    deck_name = None
    if item.deck_id:
        from library_service.db.models import Deck
        deck_stmt = select(Deck.name).where(Deck.id == item.deck_id)
        deck_result = await session.execute(deck_stmt)
        deck_name = deck_result.scalar_one_or_none()

    return LibraryItemResponse(
        id=item.id,
        catalog_item_id=item.catalog_item_id,
        catalog_card_id=str(item.catalog_item_id),
        card_name=card_name,
        set_name=card_set_name,
        artist=card_artist,
        image_uri=image_uri,
        quantity=item.quantity,
        condition=card_condition_to_string(item.condition),
        language=item.language,
        is_foil=item.is_foil,
        tags=item.tags or [],
        notes=item.notes,
        location_id=item.location_id,
        location_name=location_name,
        deck_id=item.deck_id,
        deck_name=deck_name,
        is_sideboard=item.is_sideboard,
        is_for_sale=item.is_for_sale,
        created_at=item.created_at.isoformat() if item.created_at else "",
        updated_at=item.updated_at.isoformat() if item.updated_at else "",
    )


@router.put("/items/{item_id}", response_model=LibraryItemResponse)
@router.patch("/items/{item_id}", response_model=LibraryItemResponse)
async def update_item(
    item_id: uuid.UUID,
    request: UpdateItemRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LibraryItemResponse:
    """Update an item in the library."""
    repo = LibraryRepository(session)

    # Verify library ownership
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Get item
    item = await repo.get_item_by_id(item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item {item_id} not found",
        )

    # Verify ownership
    if item.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Item does not belong to this library",
        )

    # Track changes for audit
    delta: dict[str, Any] = {}

    if request.quantity is not None and request.quantity != item.quantity:
        delta["quantity"] = {"old": item.quantity, "new": request.quantity}

    if request.condition is not None and card_condition_from_string(request.condition.value) != item.condition:
        delta["condition"] = {"old": card_condition_to_string(item.condition), "new": request.condition.value}

    if request.language is not None and request.language != item.language:
        delta["language"] = {"old": item.language, "new": request.language}

    if request.is_foil is not None and request.is_foil != item.is_foil:
        delta["is_foil"] = {"old": item.is_foil, "new": request.is_foil}

    if request.location_id != item.location_id:
        delta["location_id"] = {"old": str(item.location_id) if item.location_id else None, "new": str(request.location_id) if request.location_id else None}

    if request.deck_id != item.deck_id:
        delta["deck_id"] = {"old": str(item.deck_id) if item.deck_id else None, "new": str(request.deck_id) if request.deck_id else None}

    if request.is_sideboard is not None and request.is_sideboard != item.is_sideboard:
        delta["is_sideboard"] = {"old": item.is_sideboard, "new": request.is_sideboard}

    if request.is_for_sale is not None and request.is_for_sale != item.is_for_sale:
        delta["is_for_sale"] = {"old": item.is_for_sale, "new": request.is_for_sale}

    if request.catalog_item_id is not None and request.catalog_item_id != item.catalog_item_id:
        delta["catalog_item_id"] = {"old": str(item.catalog_item_id), "new": str(request.catalog_item_id)}

    if not delta:
        # No changes - return current item
        from sqlalchemy import select

        from library_service.db.models import Deck, LibraryLocation
        from mtcg_common.db.catalog import CatalogItem

        card_stmt = select(
            CatalogItem.canonical_name,
            CatalogItem.image_uri,
            CatalogItem.set_name,
            CatalogItem.attributes["artist"].astext.label("artist"),
        ).where(CatalogItem.id == item.catalog_item_id)
        card_result = await session.execute(card_stmt)
        card_row = card_result.first()
        card_name = card_row[0] if card_row else "Unknown Card"
        image_uri = card_row[1] if card_row else None
        card_set_name = card_row[2] if card_row else None
        card_artist = card_row[3] if card_row else None

        location_name = None
        if item.location_id:
            location_stmt = select(LibraryLocation.name).where(LibraryLocation.id == item.location_id)
            location_result = await session.execute(location_stmt)
            location_name = location_result.scalar_one_or_none()

        deck_name = None
        if item.deck_id:
            deck_stmt = select(Deck.name).where(Deck.id == item.deck_id)
            deck_result = await session.execute(deck_stmt)
            deck_name = deck_result.scalar_one_or_none()

        return LibraryItemResponse(
            id=item.id,
            catalog_item_id=item.catalog_item_id,
            catalog_card_id=str(item.catalog_item_id),
            card_name=card_name,
            set_name=card_set_name,
            artist=card_artist,
            image_uri=image_uri,
            quantity=item.quantity,
            condition=card_condition_to_string(item.condition),
            language=item.language,
            is_foil=item.is_foil,
            tags=item.tags or [],
            notes=item.notes,
            location_id=item.location_id,
            location_name=location_name,
            deck_id=item.deck_id,
            deck_name=deck_name,
            is_sideboard=item.is_sideboard,
            is_for_sale=item.is_for_sale,
            created_at=item.created_at.isoformat() if item.created_at else "",
            updated_at=item.updated_at.isoformat() if item.updated_at else "",
        )

    # Update item
    updated = await repo.update_item(
        item_id,
        quantity=request.quantity,
        condition=card_condition_from_string(request.condition.value) if request.condition else None,
        language=request.language,
        is_foil=request.is_foil,
        location_id=request.location_id,
        deck_id=request.deck_id,
        is_sideboard=request.is_sideboard,
        is_for_sale=request.is_for_sale,
        catalog_item_id=request.catalog_item_id,
    )

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item {item_id} not found after update",
        )

    # Create audit entry
    await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=library.id,
        action="updated",
        delta=delta,
        actor="api",
    )

    await session.commit()

    logger.info(f"Updated item {item.id} via API: {delta}")

    # Fetch card name from catalog_item and location name
    from sqlalchemy import select

    from library_service.db.models import LibraryLocation
    from mtcg_common.db.catalog import CatalogItem

    card_stmt = select(
        CatalogItem.canonical_name,
        CatalogItem.image_uri,
        CatalogItem.set_name,
        CatalogItem.attributes["artist"].astext.label("artist"),
    ).where(CatalogItem.id == updated.catalog_item_id)
    card_result = await session.execute(card_stmt)
    card_row = card_result.first()
    card_name = card_row[0] if card_row else "Unknown Card"
    image_uri = card_row[1] if card_row else None
    card_set_name = card_row[2] if card_row else None
    card_artist = card_row[3] if card_row else None

    # Fetch location name if location_id is set
    location_name = None
    if updated.location_id:
        location_stmt = select(LibraryLocation.name).where(LibraryLocation.id == updated.location_id)
        location_result = await session.execute(location_stmt)
        location_name = location_result.scalar_one_or_none()

    # Fetch deck name if deck_id is set
    deck_name = None
    if updated.deck_id:
        from library_service.db.models import Deck
        deck_stmt = select(Deck.name).where(Deck.id == updated.deck_id)
        deck_result = await session.execute(deck_stmt)
        deck_name = deck_result.scalar_one_or_none()

    return LibraryItemResponse(
        id=updated.id,
        catalog_item_id=updated.catalog_item_id,
        catalog_card_id=str(updated.catalog_item_id),
        card_name=card_name,
        set_name=card_set_name,
        artist=card_artist,
        image_uri=image_uri,
        quantity=updated.quantity,
        condition=card_condition_to_string(updated.condition),
        language=updated.language,
        is_foil=updated.is_foil,
        tags=updated.tags or [],
        notes=updated.notes,
        location_id=updated.location_id,
        location_name=location_name,
        deck_id=updated.deck_id,
        deck_name=deck_name,
        is_sideboard=updated.is_sideboard,
        is_for_sale=updated.is_for_sale,
        created_at=updated.created_at.isoformat() if updated.created_at else "",
        updated_at=updated.updated_at.isoformat() if updated.updated_at else "",
    )


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(
    item_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> None:
    """Delete an item from the library."""
    repo = LibraryRepository(session)

    # Verify library ownership
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Get item
    item = await repo.get_item_by_id(item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item {item_id} not found",
        )

    # Verify ownership
    if item.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Item does not belong to this library",
        )

    # Store for audit before deletion
    item_data = {
        "catalog_item_id": str(item.catalog_item_id),
        "quantity": item.quantity,
        "condition": item.condition,
    }

    # Delete item
    deleted = await repo.delete_item(item_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item {item_id} not found",
        )

    # Create audit entry
    await repo.create_audit_entry(
        library_item_id=item_id,
        library_id=library.id,
        action="removed",
        delta=item_data,
        actor="api",
    )

    await session.commit()

    logger.info(f"Deleted item {item_id} via API")


class BatchAddItemRequest(BaseModel):
    """Request to add multiple items in a single call."""

    items: list[CreateItemRequest]


class BatchAddItemError(BaseModel):
    """Error entry for a single item in a batch."""

    index: int
    reason: str


class BatchAddItemResult(BaseModel):
    """Result of a batch add operation."""

    created: int
    skipped: int
    errors: list[BatchAddItemError]


@router.post("/items/batch", response_model=BatchAddItemResult, status_code=status.HTTP_200_OK)
async def batch_add_items(
    request: BatchAddItemRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> BatchAddItemResult:
    """Add multiple items to the library in a single request.

    Processes each item independently — individual failures are captured
    in the errors list without aborting the rest of the batch.
    """
    if not request.items:
        return BatchAddItemResult(created=0, skipped=0, errors=[])

    repo = LibraryRepository(session)

    # Los mazos se validan antes de escribir nada (mismo check que add_deck_card)
    requested_deck_ids = {req.deck_id for req in request.items if req.deck_id is not None}
    for deck_id in requested_deck_ids:
        await _verify_deck_ownership(repo, deck_id, tenant_id, user_id)

    library = await repo.get_or_create_library(tenant_id, user_id)

    created = 0
    skipped = 0
    errors: list[BatchAddItemError] = []

    for index, item_req in enumerate(request.items):
        try:
            try:
                catalog_item_id = uuid.UUID(item_req.catalog_card_id)
            except ValueError:
                catalog_item_id = uuid.uuid5(uuid.NAMESPACE_DNS, item_req.catalog_card_id)

            item, was_created = await repo.upsert_item(
                library_id=library.id,
                catalog_item_id=catalog_item_id,
                quantity=item_req.quantity,
                condition=item_req.condition.value,
                language=item_req.language,
                is_foil=item_req.is_foil,
                location_id=item_req.location_id,
                deck_id=item_req.deck_id,
                is_sideboard=item_req.is_sideboard,
            )

            # library_item.deck_id es ubicacion fisica; deck_card es la decklist
            # abstracta que lee la vista del mazo: sincronizarla en la misma transaccion
            if item_req.deck_id is not None:
                await repo.create_deck_card(
                    deck_id=item_req.deck_id,
                    catalog_item_id=catalog_item_id,
                    quantity=item_req.quantity,
                    is_sideboard=item_req.is_sideboard,
                )

            if was_created:
                created += 1
            else:
                skipped += 1

        except Exception as exc:
            errors.append(BatchAddItemError(index=index, reason=str(exc)))

    await session.commit()

    return BatchAddItemResult(created=created, skipped=skipped, errors=errors)


# Location Routes


@router.get("/locations", response_model=LocationListResponse)
async def list_locations(
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationListResponse:
    """List all locations for user's library."""
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    locations = await repo.get_locations(library_id=library.id)

    # Get item counts for each location
    counts = await repo.get_items_count_by_location(library_id=library.id)

    locations_with_stats = []
    for loc in locations:
        locations_with_stats.append(
            {
                "id": loc.id,
                "library_id": loc.library_id,
                "name": loc.name,
                "description": loc.description,
                "location_type": loc.location_type,
                "item_count": counts.get(loc.id, 0),
                "created_at": loc.created_at.isoformat(),
                "updated_at": loc.updated_at.isoformat(),
            }
        )

    return LocationListResponse(locations=locations_with_stats, total=len(locations))


@router.post("/locations", response_model=LocationResponse, status_code=status.HTTP_201_CREATED)
async def create_location(
    data: LocationCreate,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationResponse:
    """Create a new location."""
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    try:
        location = await repo.create_location(
            library_id=library.id,
            name=data.name,
            description=data.description,
            location_type=data.location_type.value if data.location_type else None,
        )
        await session.commit()
        await session.refresh(location)
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Location with name '{data.name}' already exists in this library",
        ) from exc

    return LocationResponse(
        id=location.id,
        library_id=location.library_id,
        name=location.name,
        description=location.description,
        location_type=location.location_type,
        created_at=location.created_at.isoformat(),
        updated_at=location.updated_at.isoformat(),
    )


@router.get("/locations/{location_id}", response_model=LocationWithStats)
async def get_location(
    location_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationWithStats:
    """Get a specific location with item count."""
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    location = await repo.get_location(location_id)

    if not location or location.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Location not found",
        )

    # Get item count for this location (includes items in decks at this location)
    counts = await repo.get_items_count_by_location(library_id=library.id)
    item_count = counts.get(location_id, 0)

    return LocationWithStats(
        id=location.id,
        library_id=location.library_id,
        name=location.name,
        description=location.description,
        location_type=location.location_type,
        item_count=item_count,
        created_at=location.created_at.isoformat(),
        updated_at=location.updated_at.isoformat(),
    )


@router.put("/locations/{location_id}", response_model=LocationResponse)
async def update_location(
    location_id: uuid.UUID,
    data: LocationUpdate,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationResponse:
    """Update a location."""
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Verify ownership
    existing = await repo.get_location(location_id)
    if not existing or existing.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Location not found",
        )

    location = await repo.update_location(
        location_id=location_id,
        name=data.name,
        description=data.description,
        location_type=data.location_type.value if data.location_type else None,
    )

    await session.commit()

    if location is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Location {location_id} not found after update",
        )

    await session.refresh(location)

    return LocationResponse(
        id=location.id,
        library_id=location.library_id,
        name=location.name,
        description=location.description,
        location_type=location.location_type,
        created_at=location.created_at.isoformat(),
        updated_at=location.updated_at.isoformat(),
    )


@router.delete("/locations/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_location(
    location_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> None:
    """Delete a location."""
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Verify ownership
    location = await repo.get_location(location_id)
    if not location or location.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Location not found",
        )

    try:
        await repo.delete_location(location_id)
        await session.commit()
        logger.info(f"Deleted location {location_id}")
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e


@router.get("/locations/{location_id}/items", response_model=LibraryListResponse)
async def get_location_items(
    location_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=100, description="Items per page"),
    search: str | None = Query(None, description="Search term for card name"),
    condition: CardCondition | None = Query(None, description="Filter by condition"),
    is_foil: bool | None = Query(None, description="Filter by foil status"),
    set_code: str | None = Query(None, description="Filter by set code (e.g., dmu, neo)"),
    colors: str | None = Query(None, description="Filter by colors, comma-separated (e.g., U,B for UB cards)"),
    min_price: float | None = Query(None, ge=0, description="Filter by minimum USD price"),
    max_price: float | None = Query(None, ge=0, description="Filter by maximum USD price"),
) -> LibraryListResponse:
    """Get all items in a specific location.

    Advanced filters (set_code, colors, price) require catalog data.
    """
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Parse colors from comma-separated string
    colors_list = None
    if colors:
        colors_list = [c.strip().upper() for c in colors.split(",") if c.strip()]
        # Validate colors
        valid_colors = {"W", "U", "B", "R", "G", "C"}
        for color in colors_list:
            if color not in valid_colors:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid color '{color}'. Valid colors: W, U, B, R, G, C",
                )

    # Verify location exists and belongs to library
    location = await repo.get_location(location_id)
    if not location or location.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Location not found",
        )

    # Get items filtered by location
    items, total = await repo.get_items_by_location(
        library_id=library.id,
        location_id=location_id,
        page=page,
        limit=limit,
        search=search,
        condition=condition.value if condition else None,
        is_foil=is_foil,
        set_code=set_code,
        colors=colors_list,
        min_price=min_price,
        max_price=max_price,
    )

    # Fetch card names from catalog_item in bulk
    from sqlalchemy import select

    from library_service.db.models import LibraryLocation
    from mtcg_common.db.catalog import CatalogItem

    # Collect all catalog_item_ids
    catalog_ids = {item.catalog_item_id for item in items}

    # Fetch all names, set names, artists and image URIs in a single query
    card_names: dict[uuid.UUID, str] = {}
    card_set_names: dict[uuid.UUID, str | None] = {}
    card_artists: dict[uuid.UUID, str | None] = {}
    card_images: dict[uuid.UUID, str | None] = {}
    if catalog_ids:
        card_stmt = select(
            CatalogItem.id,
            CatalogItem.canonical_name,
            CatalogItem.set_name,
            CatalogItem.image_uri,
            CatalogItem.attributes["artist"].astext.label("artist"),
        ).where(CatalogItem.id.in_(catalog_ids))
        card_result = await session.execute(card_stmt)
        for row in card_result:
            card_names[row[0]] = row[1]
            card_set_names[row[0]] = row[2]
            card_artists[row[0]] = row[4]
            card_images[row[0]] = row[3]

    # Collect all location_ids and fetch location names in bulk
    loc_ids = {item.location_id for item in items if item.location_id}
    loc_names: dict[uuid.UUID, str] = {}
    if loc_ids:
        loc_stmt = select(LibraryLocation.id, LibraryLocation.name).where(
            LibraryLocation.id.in_(loc_ids)
        )
        loc_result = await session.execute(loc_stmt)
        loc_names = {row[0]: row[1] for row in loc_result}

    # Bulk fetch deck names
    deck_ids_loc = {item.deck_id for item in items if item.deck_id}
    deck_names_loc: dict[uuid.UUID, str] = {}
    if deck_ids_loc:
        from library_service.db.models import Deck
        dk_stmt = select(Deck.id, Deck.name).where(Deck.id.in_(deck_ids_loc))
        dk_result = await session.execute(dk_stmt)
        deck_names_loc = {row[0]: row[1] for row in dk_result}

    return LibraryListResponse(
        items=[
            LibraryItemResponse(
                id=item.id,
                catalog_item_id=item.catalog_item_id,
                catalog_card_id=str(item.catalog_item_id),
                card_name=card_names.get(item.catalog_item_id, "Unknown Card"),
                set_name=card_set_names.get(item.catalog_item_id),
                artist=card_artists.get(item.catalog_item_id),
                image_uri=card_images.get(item.catalog_item_id),
                quantity=item.quantity,
                condition=card_condition_to_string(item.condition),
                language=item.language,
                is_foil=item.is_foil,
                tags=item.tags or [],
                notes=item.notes,
                location_id=item.location_id,
                location_name=loc_names.get(item.location_id) if item.location_id else None,
                deck_id=item.deck_id,
                deck_name=deck_names_loc.get(item.deck_id) if item.deck_id else None,
                is_sideboard=item.is_sideboard,
                is_for_sale=item.is_for_sale,
                created_at=item.created_at.isoformat() if item.created_at else "",
                updated_at=item.updated_at.isoformat() if item.updated_at else "",
            )
            for item in items
        ],
        total=total,
        page=page,
        limit=limit,
    )


@router.put("/items/{item_id}/location", response_model=ItemLocationResponse)
async def update_item_location(
    item_id: uuid.UUID,
    data: ItemLocationUpdate,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> ItemLocationResponse:
    """Move an item to a different location."""
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Get item
    item = await repo.get_item_by_id(item_id)
    if not item or item.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Item not found",
        )

    # If location specified, verify it exists and belongs to library
    location_name = None
    if data.location_id:
        location = await repo.get_location(data.location_id)
        if not location or location.library_id != library.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid location",
            )
        location_name = location.name

    # Update location
    old_location_id = item.location_id
    item.location_id = data.location_id

    # Create audit entry
    await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=library.id,
        action="updated",
        delta={
            "location_id": {
                "old": str(old_location_id) if old_location_id else None,
                "new": str(data.location_id) if data.location_id else None,
            },
        },
        actor="api",
    )

    await session.commit()
    await session.refresh(item)

    return ItemLocationResponse(
        id=item.id,
        catalog_item_id=item.catalog_item_id,
        location_id=item.location_id,
        location_name=location_name,
    )


@router.get("/locations/{location_id}/stats", response_model=LocationStatsResponse)
async def get_location_stats(
    location_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationStatsResponse:
    """Get statistics for a specific location."""
    repo = LibraryRepository(session)
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Verify location exists and belongs to library
    location = await repo.get_location(location_id)
    if not location or location.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Location not found",
        )

    stats = await repo.get_location_stats(location_id)
    if stats is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Location not found",
        )

    return LocationStatsResponse(**stats)
