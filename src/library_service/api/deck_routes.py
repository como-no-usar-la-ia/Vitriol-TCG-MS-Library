"""FastAPI routes for Deck management in Library Service."""

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from library_service.api.dependencies import DbSession, TenantId, UserId
from library_service.api.routes import LibraryItemResponse, LibraryListResponse
from library_service.db.repository import LibraryRepository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/decks", tags=["decks"])


# ========================================
# Request/Response Models
# ========================================


class DeckResponse(BaseModel):
    """Deck response."""

    id: uuid.UUID
    name: str
    game_id: uuid.UUID
    format_id: uuid.UUID | None = None
    description: str | None = None
    location_id: uuid.UUID | None = None
    commander_id: uuid.UUID | None = None
    card_count: int
    is_archived: bool
    created_at: str
    updated_at: str

    model_config = ConfigDict(from_attributes=True)


class DeckListResponse(BaseModel):
    """Deck list response."""

    items: list[DeckResponse]
    total: int


class DeckCreateRequest(BaseModel):
    """Request to create a new deck."""

    name: str = Field(..., min_length=1, max_length=200, description="Deck name")
    game_id: uuid.UUID = Field(..., description="Game UUID (MTG, Pokémon, etc.)")
    format_id: uuid.UUID | None = Field(None, description="Format UUID (Standard, Modern, etc.)")
    description: str | None = Field(None, description="Deck description")
    location_id: uuid.UUID | None = Field(None, description="Location where deck is stored")
    commander_id: uuid.UUID | None = Field(None, description="Commander card ID (for Commander format)")


class DeckUpdateRequest(BaseModel):
    """Request to update a deck."""

    name: str | None = Field(None, min_length=1, max_length=200, description="Deck name")
    description: str | None = Field(None, description="Deck description")
    location_id: uuid.UUID | None = Field(None, description="Location where deck is stored (null to unset)")
    format_id: uuid.UUID | None = Field(None, description="Format UUID")
    is_archived: bool | None = Field(None, description="Archive/unarchive deck")


class DeckStatsResponse(BaseModel):
    """Deck statistics response."""

    deck_id: str
    name: str
    card_count: int
    actual_card_count: int
    item_count: int
    location_id: str | None
    is_archived: bool


# ========================================
# Helper Functions
# ========================================


def _deck_to_response(deck: Any) -> DeckResponse:
    """Convert Deck model to response schema."""
    return DeckResponse(
        id=deck.id,
        name=deck.name,
        game_id=deck.game_id,
        format_id=deck.format_id,
        description=deck.description,
        location_id=deck.location_id,
        commander_id=deck.commander_id,
        card_count=deck.card_count,
        is_archived=deck.is_archived,
        created_at=deck.created_at.isoformat() if deck.created_at else "",
        updated_at=deck.updated_at.isoformat() if deck.updated_at else "",
    )


# ========================================
# Deck CRUD Endpoints
# ========================================


@router.post("", response_model=DeckResponse, status_code=status.HTTP_201_CREATED)
async def create_deck(
    request: DeckCreateRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> DeckResponse:
    """Create a new deck.

    Args:
        request: Deck creation request
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID

    Returns:
        Created deck
    """
    repo = LibraryRepository(session)

    deck = await repo.create_deck(
        tenant_id=tenant_id,
        user_id=user_id,
        name=request.name,
        game_id=request.game_id,
        format_id=request.format_id,
        description=request.description,
        location_id=request.location_id,
        commander_id=request.commander_id,
    )

    await session.commit()
    logger.info(f"Created deck {deck.id} for user {user_id}")

    return _deck_to_response(deck)


@router.get("", response_model=DeckListResponse)
async def list_decks(
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    game_id: uuid.UUID | None = Query(None, description="Filter by game ID"),
    format_id: uuid.UUID | None = Query(None, description="Filter by format ID"),
    location_id: uuid.UUID | None = Query(None, description="Filter by location/container ID"),
    include_archived: bool = Query(False, description="Include archived decks"),
) -> DeckListResponse:
    """List all decks for the user.

    Args:
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID
        game_id: Filter by game
        format_id: Filter by format
        location_id: Filter by location/container
        include_archived: Include archived decks

    Returns:
        List of decks
    """
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"list_decks called with location_id={location_id}, game_id={game_id}")

    repo = LibraryRepository(session)

    decks = await repo.get_decks_by_user(
        tenant_id=tenant_id,
        user_id=user_id,
        game_id=game_id,
        format_id=format_id,
        location_id=location_id,
        include_archived=include_archived,
    )

    logger.info(f"Found {len(decks)} decks")

    return DeckListResponse(
        items=[_deck_to_response(d) for d in decks],
        total=len(decks),
    )


@router.get("/{deck_id}", response_model=DeckResponse)
async def get_deck(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> DeckResponse:
    """Get a specific deck.

    Args:
        deck_id: Deck UUID
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID

    Returns:
        Deck details

    Raises:
        404: Deck not found
    """
    repo = LibraryRepository(session)

    deck = await repo.get_deck(deck_id)
    if deck is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    # Verify ownership
    if str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    return _deck_to_response(deck)


@router.patch("/{deck_id}", response_model=DeckResponse)
async def update_deck(
    deck_id: uuid.UUID,
    request: DeckUpdateRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> DeckResponse:
    """Update a deck.

    Args:
        deck_id: Deck UUID
        request: Update request
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID

    Returns:
        Updated deck

    Raises:
        404: Deck not found
    """
    repo = LibraryRepository(session)

    # Verify ownership first
    deck = await repo.get_deck(deck_id)
    if deck is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    if str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    # Update
    updated_deck = await repo.update_deck(
        deck_id=deck_id,
        name=request.name,
        description=request.description,
        location_id=request.location_id,
        format_id=request.format_id,
        is_archived=request.is_archived,
    )

    await session.commit()
    await session.refresh(updated_deck)
    logger.info(f"Updated deck {deck_id}")

    return _deck_to_response(updated_deck)


@router.delete("/{deck_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_deck(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> None:
    """Delete a deck.

    Note: This will unassign all cards from the deck (SET NULL).

    Args:
        deck_id: Deck UUID
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID

    Raises:
        404: Deck not found
    """
    repo = LibraryRepository(session)

    # Verify ownership first
    deck = await repo.get_deck(deck_id)
    if deck is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    if str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    deleted = await repo.delete_deck(deck_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    await session.commit()
    logger.info(f"Deleted deck {deck_id}")


@router.get("/{deck_id}/items", response_model=LibraryListResponse)
async def get_deck_items(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=100, description="Items per page"),
) -> LibraryListResponse:
    """Get all items in a deck.

    Args:
        deck_id: Deck UUID
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID
        page: Page number
        limit: Items per page

    Returns:
        List of items in the deck

    Raises:
        404: Deck not found
    """
    repo = LibraryRepository(session)

    # Verify ownership first
    deck = await repo.get_deck(deck_id)
    if deck is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    if str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    items, total = await repo.get_deck_items(
        deck_id=deck_id,
        page=page,
        limit=limit,
    )

    # Fetch card names and images from catalog_item in bulk
    from catalog_service.db.models import CatalogItem
    from library_service.db.models import LibraryLocation, card_condition_to_string
    from sqlalchemy import select

    # Collect all catalog_item_ids
    catalog_ids = {item.catalog_item_id for item in items}

    # Fetch all names and images in a single query
    card_data: dict[uuid.UUID, tuple[str, str | None]] = {}
    if catalog_ids:
        card_stmt = select(CatalogItem.id, CatalogItem.canonical_name, CatalogItem.image_uri).where(
            CatalogItem.id.in_(catalog_ids)
        )
        card_result = await session.execute(card_stmt)
        card_data = {row[0]: (row[1], row[2]) for row in card_result}

    # Fetch deck's location name if deck has a location
    deck_location_name = None
    if deck.location_id:
        loc_stmt = select(LibraryLocation.name).where(LibraryLocation.id == deck.location_id)
        loc_result = await session.execute(loc_stmt)
        deck_location_name = loc_result.scalar_one_or_none()

    item_responses = []
    for item in items:
        card_name, image_uri = card_data.get(item.catalog_item_id, ("Unknown Card", None))
        item_responses.append(
            LibraryItemResponse(
                id=item.id,
                catalog_item_id=item.catalog_item_id,
                catalog_card_id=str(item.catalog_item_id),
                card_name=card_name,
                image_uri=image_uri,
                quantity=item.quantity,
                condition=card_condition_to_string(item.condition),
                language=item.language,
                is_foil=item.is_foil,
                tags=item.tags or [],
                notes=item.notes,
                location_id=item.location_id,
                location_name=None,
                deck_id=item.deck_id,
                deck_name=deck.name,
                deck_location_name=deck_location_name,
                created_at=item.created_at.isoformat() if item.created_at else "",
                updated_at=item.updated_at.isoformat() if item.updated_at else "",
            )
        )

    return LibraryListResponse(
        items=item_responses,
        total=total,
        page=page,
        limit=limit,
    )


@router.get("/{deck_id}/stats", response_model=DeckStatsResponse)
async def get_deck_stats(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> DeckStatsResponse:
    """Get statistics for a deck.

    Args:
        deck_id: Deck UUID
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID

    Returns:
        Deck statistics

    Raises:
        404: Deck not found
    """
    repo = LibraryRepository(session)

    # Verify ownership first
    deck = await repo.get_deck(deck_id)
    if deck is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    if str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    stats = await repo.get_deck_stats(deck_id)
    return DeckStatsResponse(**stats)


__all__ = ["router"]
