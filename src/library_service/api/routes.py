"""FastAPI routes for Library Service."""

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from library_service.api.dependencies import DbSession, TenantId, UserId
from library_service.db.repository import LibraryRepository
from mtcg_events.types import CardCondition

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/library", tags=["library"])


# Request/Response Models
class LibraryItemResponse(BaseModel):
    """Library item response."""

    id: uuid.UUID
    catalog_card_id: str
    card_name: str
    quantity: int
    condition: str
    language: str
    is_foil: bool
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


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


class UpdateItemRequest(BaseModel):
    """Request to update a library item."""

    quantity: int | None = Field(None, ge=0, description="New quantity")
    condition: CardCondition | None = Field(None, description="New condition")
    language: str | None = Field(None, description="New language")
    is_foil: bool | None = Field(None, description="New foil status")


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
) -> LibraryListResponse:
    """List items in the user's library.

    Supports pagination and filtering by various criteria.
    """
    repo = LibraryRepository(session)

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
    )

    return LibraryListResponse(
        items=[
            LibraryItemResponse(
                id=item.id,
                catalog_card_id=item.catalog_card_id,
                card_name=item.card_name,
                quantity=item.quantity,
                condition=item.condition,
                language=item.language,
                is_foil=item.is_foil,
                created_at=item.created_at.isoformat(),
                updated_at=item.updated_at.isoformat(),
            )
            for item in items
        ],
        total=total,
        page=page,
        limit=limit,
    )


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

    # Get or create library
    library = await repo.get_or_create_library(tenant_id, user_id)

    # Generate a temporary catalog_item_id for manual entries
    catalog_item_id = uuid.uuid4()

    # Create item
    item, was_created = await repo.upsert_item(
        library_id=library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id=request.catalog_card_id,
        card_name=request.catalog_card_id,  # Use catalog_card_id as name for now
        quantity=request.quantity,
        condition=request.condition.value,
        language=request.language,
        is_foil=request.is_foil,
    )

    # Create audit entry
    await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=library.id,
        action="added",
        catalog_card_id=request.catalog_card_id,
        card_name=request.catalog_card_id,
        tenant_id=tenant_id,
        user_id=user_id,
        source="api",
        new_values={
            "quantity": request.quantity,
            "condition": request.condition.value,
            "language": request.language,
            "is_foil": request.is_foil,
        },
    )

    await session.commit()

    logger.info(f"Created item {item.id} via API: {request.catalog_card_id}")

    return LibraryItemResponse(
        id=item.id,
        catalog_card_id=item.catalog_card_id,
        card_name=item.card_name,
        quantity=item.quantity,
        condition=item.condition,
        language=item.language,
        is_foil=item.is_foil,
        created_at=item.created_at.isoformat(),
        updated_at=item.updated_at.isoformat(),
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

    return LibraryItemResponse(
        id=item.id,
        catalog_card_id=item.catalog_card_id,
        card_name=item.card_name,
        quantity=item.quantity,
        condition=item.condition,
        language=item.language,
        is_foil=item.is_foil,
        created_at=item.created_at.isoformat(),
        updated_at=item.updated_at.isoformat(),
    )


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

    # Store old values for audit
    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}

    if request.quantity is not None and request.quantity != item.quantity:
        old_values["quantity"] = item.quantity
        new_values["quantity"] = request.quantity

    if request.condition is not None and request.condition.value != item.condition:
        old_values["condition"] = item.condition
        new_values["condition"] = request.condition.value

    if request.language is not None and request.language != item.language:
        old_values["language"] = item.language
        new_values["language"] = request.language

    if request.is_foil is not None and request.is_foil != item.is_foil:
        old_values["is_foil"] = item.is_foil
        new_values["is_foil"] = request.is_foil

    if not new_values:
        # No changes
        return LibraryItemResponse(
            id=item.id,
            catalog_card_id=item.catalog_card_id,
            card_name=item.card_name,
            quantity=item.quantity,
            condition=item.condition,
            language=item.language,
            is_foil=item.is_foil,
            created_at=item.created_at.isoformat(),
            updated_at=item.updated_at.isoformat(),
        )

    # Update item
    updated = await repo.update_item(
        item_id,
        quantity=request.quantity,
        condition=request.condition.value if request.condition else None,
        language=request.language,
        is_foil=request.is_foil,
    )

    # Create audit entry
    await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=library.id,
        action="updated",
        catalog_card_id=item.catalog_card_id,
        card_name=item.card_name,
        tenant_id=tenant_id,
        user_id=user_id,
        source="api",
        old_values=old_values,
        new_values=new_values,
        changes=new_values,
    )

    await session.commit()

    logger.info(f"Updated item {item.id} via API: {new_values}")

    return LibraryItemResponse(
        id=updated.id,
        catalog_card_id=updated.catalog_card_id,
        card_name=updated.card_name,
        quantity=updated.quantity,
        condition=updated.condition,
        language=updated.language,
        is_foil=updated.is_foil,
        created_at=updated.created_at.isoformat(),
        updated_at=updated.updated_at.isoformat(),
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
        "catalog_card_id": item.catalog_card_id,
        "card_name": item.card_name,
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
        catalog_card_id=item_data["catalog_card_id"],
        card_name=item_data["card_name"],
        tenant_id=tenant_id,
        user_id=user_id,
        source="api",
        old_values=item_data,
    )

    await session.commit()

    logger.info(f"Deleted item {item_id} via API")
