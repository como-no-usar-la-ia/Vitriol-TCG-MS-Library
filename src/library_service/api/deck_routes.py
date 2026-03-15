"""FastAPI routes for Deck management in Library Service."""

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from library_service.api.dependencies import DbSession, TenantId, UserId
from library_service.api.routes import LibraryItemResponse, LibraryListResponse
from library_service.db.repository import LibraryRepository
from library_service.deckbuilder import (
    DeckAnalyzer,
    DeckSuggester,
    DeckValidator,
)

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
    commander_id: uuid.UUID | None = Field(None, description="Commander card ID (for Commander format)")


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

    # Update - only pass fields that were explicitly set in the request
    provided = request.model_dump(exclude_unset=True)

    updated_deck = await repo.update_deck(
        deck_id=deck_id,
        name=provided.get("name", ...),
        description=provided.get("description", ...),
        location_id=provided.get("location_id", ...),
        format_id=provided.get("format_id", ...),
        is_archived=provided.get("is_archived", ...),
        commander_id=provided.get("commander_id", ...),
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
    from mtcg_common.db.catalog import CatalogItem
    from sqlalchemy import select

    from library_service.db.models import LibraryLocation, card_condition_to_string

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
    return DeckStatsResponse.model_validate(stats)


# ========================================
# Deckbuilder Endpoints
# ========================================


class ValidationIssueResponse(BaseModel):
    """Validation issue response."""

    severity: str
    code: str
    message: str
    details: dict = {}


class ValidateDeckResponse(BaseModel):
    """Deck validation response."""

    deck_id: str
    is_valid: bool
    format_name: str
    issues: list[ValidationIssueResponse]
    total_cards: int
    unique_cards: int
    commander: str | None = None
    stats: dict = {}


class ManaCurvePointResponse(BaseModel):
    """Mana curve point."""

    cmc: int
    count: int
    cards: list[str] = []


class ColorDistributionResponse(BaseModel):
    """Color distribution."""

    color: str
    count: int
    percentage: float
    symbols: str


class TypeDistributionResponse(BaseModel):
    """Type distribution."""

    type_name: str
    count: int
    percentage: float


class AnalyzeDeckResponse(BaseModel):
    """Deck analysis response."""

    deck_id: str
    deck_name: str
    total_cards: int
    unique_cards: int
    mana_curve: list[ManaCurvePointResponse]
    average_cmc: float
    color_distribution: list[ColorDistributionResponse]
    color_identity: list[str]
    type_distribution: list[TypeDistributionResponse]
    estimated_price_usd: float | None = None
    commander: str | None = None
    land_count: int = 0
    creature_count: int = 0
    spell_count: int = 0
    non_land_permanents: int = 0


class DeckReferenceResponse(BaseModel):
    """Reference to a deck where a card is used."""

    deck_id: str
    deck_name: str
    quantity: int


class SuggestedCardResponse(BaseModel):
    """Suggested card."""

    card_name: str
    catalog_item_id: str
    reason: str
    relevance_score: float
    type_line: str | None = None
    mana_cost: str | None = None
    image_uri: str | None = None

    # Collection availability
    in_collection: bool = False
    available_count: int = 0
    other_decks: list[DeckReferenceResponse] = []


class SuggestDeckResponse(BaseModel):
    """Deck suggestions response."""

    deck_id: str
    deck_name: str
    current_card_count: int
    suggestions: list[SuggestedCardResponse]
    mana_curve_suggestions: list[SuggestedCardResponse] = []
    color_balance_suggestions: list[SuggestedCardResponse] = []
    archetype_suggestions: list[SuggestedCardResponse] = []


# ========================================
# DeckCard CRUD Endpoints
# ========================================


class DeckCardCreateRequest(BaseModel):
    """Request para agregar una carta a la lista del mazo."""

    catalog_item_id: uuid.UUID = Field(..., description="UUID del CatalogItem (versión canónica)")
    quantity: int = Field(1, ge=1, le=99, description="Cantidad de copias")
    is_sideboard: bool = Field(False, description="True si va al sideboard")
    preferred_print_id: uuid.UUID | None = Field(
        None, description="UUID del CatalogItem preferido para impresión de proxy"
    )


class DeckCardUpdateRequest(BaseModel):
    """Request para actualizar una carta de la lista del mazo."""

    quantity: int | None = Field(None, ge=1, le=99, description="Nueva cantidad")
    preferred_print_id: uuid.UUID | None = Field(
        None, description="Versión preferida para proxy (null = limpiar)"
    )
    clear_preferred_print: bool = Field(False, description="Si True, limpia preferred_print_id")


class DeckCardResponse(BaseModel):
    """Carta en la lista del mazo con estado de disponibilidad."""

    id: str
    deck_id: str
    catalog_item_id: str
    preferred_print_id: str | None = None
    quantity: int
    is_sideboard: bool
    card_name: str
    type_line: str | None = None
    mana_cost: str | None = None
    cmc: float | None = None
    image_uri: str | None = None
    proxy_image_uri: str | None = None
    owned_count: int
    proxy_count: int
    created_at: str
    updated_at: str


class DeckCardListResponse(BaseModel):
    """Lista de cartas del mazo con totales."""

    items: list[DeckCardResponse]
    total: int
    total_quantity: int
    total_owned: int
    total_proxies: int


async def _verify_deck_ownership(
    repo: LibraryRepository,
    deck_id: uuid.UUID,
    tenant_id: uuid.UUID,
    user_id: str,
) -> Any:
    """Verificar que el deck existe y pertenece al usuario. Retorna el deck."""
    deck = await repo.get_deck(deck_id)
    if deck is None or str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )
    return deck


@router.post("/{deck_id}/cards", response_model=DeckCardResponse, status_code=status.HTTP_201_CREATED)
async def add_deck_card(
    deck_id: uuid.UUID,
    request: DeckCardCreateRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> DeckCardResponse:
    """Agregar una carta a la lista del mazo.

    Si la carta ya está en el mazo con el mismo is_sideboard, incrementa quantity.
    """
    repo = LibraryRepository(session)
    await _verify_deck_ownership(repo, deck_id, tenant_id, user_id)

    deck_card = await repo.create_deck_card(
        deck_id=deck_id,
        catalog_item_id=request.catalog_item_id,
        quantity=request.quantity,
        is_sideboard=request.is_sideboard,
        preferred_print_id=request.preferred_print_id,
    )
    await session.commit()

    library = await repo.get_or_create_library(tenant_id, user_id)
    items, _, _, _ = await repo.get_deck_cards(
        deck_id=deck_id,
        library_id=library.id,
        page=1,
        limit=1,
    )
    # Filtrar el item recién creado
    for item in items:
        if item["id"] == str(deck_card.id):
            return DeckCardResponse(**item)

    # Fallback sin owned_count si no se encontró en la lista (raro)
    return DeckCardResponse(
        id=str(deck_card.id),
        deck_id=str(deck_card.deck_id),
        catalog_item_id=str(deck_card.catalog_item_id),
        preferred_print_id=str(deck_card.preferred_print_id) if deck_card.preferred_print_id else None,
        quantity=deck_card.quantity,
        is_sideboard=deck_card.is_sideboard,
        card_name="",
        owned_count=0,
        proxy_count=deck_card.quantity,
        created_at=deck_card.created_at.isoformat() if deck_card.created_at else "",
        updated_at=deck_card.updated_at.isoformat() if deck_card.updated_at else "",
    )


@router.get("/{deck_id}/cards", response_model=DeckCardListResponse)
async def list_deck_cards(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    is_sideboard: bool | None = Query(None, description="Filtrar por main deck (false) o sideboard (true)"),
    only_proxies: bool = Query(False, description="Solo cartas con proxy_count > 0"),
    page: int = Query(1, ge=1, description="Número de página"),
    limit: int = Query(100, ge=1, le=200, description="Items por página"),
) -> DeckCardListResponse:
    """Listar cartas del mazo con estado de disponibilidad (owned_count, proxy_count)."""
    repo = LibraryRepository(session)
    await _verify_deck_ownership(repo, deck_id, tenant_id, user_id)

    library = await repo.get_or_create_library(tenant_id, user_id)
    items, total, total_owned, total_proxies = await repo.get_deck_cards(
        deck_id=deck_id,
        library_id=library.id,
        is_sideboard=is_sideboard,
        only_proxies=only_proxies,
        page=page,
        limit=limit,
    )

    total_quantity = sum(i["quantity"] for i in items)

    return DeckCardListResponse(
        items=[DeckCardResponse(**i) for i in items],
        total=total,
        total_quantity=total_quantity,
        total_owned=total_owned,
        total_proxies=total_proxies,
    )


@router.patch("/{deck_id}/cards/{card_id}", response_model=DeckCardResponse)
async def update_deck_card(
    deck_id: uuid.UUID,
    card_id: uuid.UUID,
    request: DeckCardUpdateRequest,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> DeckCardResponse:
    """Actualizar cantidad o arte de proxy de una carta en el mazo."""
    repo = LibraryRepository(session)
    await _verify_deck_ownership(repo, deck_id, tenant_id, user_id)

    deck_card = await repo.get_deck_card(card_id)
    if deck_card is None or deck_card.deck_id != deck_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DeckCard {card_id} not found in deck {deck_id}",
        )

    updated = await repo.update_deck_card(
        deck_card_id=card_id,
        quantity=request.quantity,
        preferred_print_id=request.preferred_print_id,
        clear_preferred_print=request.clear_preferred_print,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="DeckCard not found")

    await session.commit()

    library = await repo.get_or_create_library(tenant_id, user_id)
    items, _, _, _ = await repo.get_deck_cards(deck_id=deck_id, library_id=library.id, page=1, limit=200)
    for item in items:
        if item["id"] == str(card_id):
            return DeckCardResponse(**item)

    return DeckCardResponse(
        id=str(updated.id),
        deck_id=str(updated.deck_id),
        catalog_item_id=str(updated.catalog_item_id),
        preferred_print_id=str(updated.preferred_print_id) if updated.preferred_print_id else None,
        quantity=updated.quantity,
        is_sideboard=updated.is_sideboard,
        card_name="",
        owned_count=0,
        proxy_count=updated.quantity,
        created_at=updated.created_at.isoformat() if updated.created_at else "",
        updated_at=updated.updated_at.isoformat() if updated.updated_at else "",
    )


@router.delete("/{deck_id}/cards/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_deck_card(
    deck_id: uuid.UUID,
    card_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> None:
    """Eliminar una carta de la lista del mazo."""
    repo = LibraryRepository(session)
    await _verify_deck_ownership(repo, deck_id, tenant_id, user_id)

    deck_card = await repo.get_deck_card(card_id)
    if deck_card is None or deck_card.deck_id != deck_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DeckCard {card_id} not found in deck {deck_id}",
        )

    deleted = await repo.delete_deck_card(card_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="DeckCard not found")

    await session.commit()


@router.post("/{deck_id}/validate", response_model=ValidateDeckResponse)
async def validate_deck(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    format_name: str | None = Query(None, description="Format to validate against (uses deck format if None)"),
) -> ValidateDeckResponse:
    """Validate a deck against format rules.

    Checks deck size, card copies, banned/restricted lists.

    Args:
        deck_id: Deck UUID
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID
        format_name: Format to validate against (optional)

    Returns:
        Validation result with is_valid, issues, and stats

    Raises:
        404: Deck not found
    """
    # Verify ownership
    repo = LibraryRepository(session)
    deck = await repo.get_deck(deck_id)

    if deck is None or str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    # Run validation
    validator = DeckValidator(session)
    result = await validator.validate(deck_id, format_name)

    return ValidateDeckResponse(
        deck_id=str(deck_id),
        is_valid=result.is_valid,
        format_name=result.format_name,
        issues=[
            ValidationIssueResponse(
                severity=i.severity,
                code=i.code,
                message=i.message,
                details=i.details,
            )
            for i in result.issues
        ],
        total_cards=result.total_cards,
        unique_cards=result.unique_cards,
        commander=result.commander,
        stats=result.stats,
    )


@router.get("/{deck_id}/analyze", response_model=AnalyzeDeckResponse)
async def analyze_deck(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> AnalyzeDeckResponse:
    """Analyze deck composition and statistics.

    Provides mana curve, color distribution, type breakdown.

    Args:
        deck_id: Deck UUID
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID

    Returns:
        Complete deck analysis

    Raises:
        404: Deck not found
    """
    # Verify ownership
    repo = LibraryRepository(session)
    deck = await repo.get_deck(deck_id)

    if deck is None or str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    # Run analysis
    analyzer = DeckAnalyzer(session)
    result = await analyzer.analyze(deck_id)

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} analysis failed",
        )

    return AnalyzeDeckResponse(
        deck_id=result.deck_id,
        deck_name=result.deck_name,
        total_cards=result.total_cards,
        unique_cards=result.unique_cards,
        mana_curve=[
            ManaCurvePointResponse(
                cmc=p.cmc,
                count=p.count,
                cards=p.cards,
            )
            for p in result.mana_curve
        ],
        average_cmc=result.average_cmc,
        color_distribution=[
            ColorDistributionResponse(
                color=c.color,
                count=c.count,
                percentage=c.percentage,
                symbols=c.symbols,
            )
            for c in result.color_distribution
        ],
        color_identity=result.color_identity,
        type_distribution=[
            TypeDistributionResponse(
                type_name=t.type_name,
                count=t.count,
                percentage=t.percentage,
            )
            for t in result.type_distribution
        ],
        estimated_price_usd=result.estimated_price_usd,
        commander=result.commander,
        land_count=result.land_count,
        creature_count=result.creature_count,
        spell_count=result.spell_count,
        non_land_permanents=result.non_land_permanents,
    )


@router.get("/{deck_id}/suggestions", response_model=SuggestDeckResponse)
async def get_deck_suggestions(
    deck_id: uuid.UUID,
    session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
    limit: int = Query(10, ge=1, le=50, description="Maximum suggestions"),
) -> SuggestDeckResponse:
    """Get card suggestions for deck improvement.

    Suggests cards based on color identity, format staples, and gaps.

    Args:
        deck_id: Deck UUID
        session: Database session
        tenant_id: Tenant ID
        user_id: User ID
        limit: Maximum suggestions

    Returns:
        Deck suggestions with reasons

    Raises:
        404: Deck not found
    """
    # Verify ownership
    repo = LibraryRepository(session)
    deck = await repo.get_deck(deck_id)

    if deck is None or str(deck.tenant_id) != str(tenant_id) or deck.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} not found",
        )

    # Get suggestions
    suggester = DeckSuggester(session)
    result = await suggester.suggest(deck_id, limit=limit)

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deck {deck_id} suggestions failed",
        )

    def to_card_response(s: Any) -> SuggestedCardResponse:
        return SuggestedCardResponse(
            card_name=s.card_name,
            catalog_item_id=s.catalog_item_id,
            reason=s.reason,
            relevance_score=s.relevance_score,
            type_line=s.type_line,
            mana_cost=s.mana_cost,
            image_uri=s.image_uri,
            in_collection=s.in_collection,
            available_count=s.available_count,
            other_decks=[
                DeckReferenceResponse(
                    deck_id=d.deck_id,
                    deck_name=d.deck_name,
                    quantity=d.quantity,
                )
                for d in s.other_decks
            ],
        )

    return SuggestDeckResponse(
        deck_id=result.deck_id,
        deck_name=result.deck_name,
        current_card_count=result.current_card_count,
        suggestions=[to_card_response(s) for s in result.suggestions],
        mana_curve_suggestions=[to_card_response(s) for s in result.mana_curve_suggestions],
        color_balance_suggestions=[to_card_response(s) for s in result.color_balance_suggestions],
        archetype_suggestions=[to_card_response(s) for s in result.archetype_suggestions],
    )


__all__ = ["router"]
