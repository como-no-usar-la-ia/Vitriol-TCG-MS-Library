"""Pydantic schemas for Library Service API requests/responses."""

import uuid
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class LocationType(StrEnum):
    """Tipos de ubicación física."""

    BINDER = "binder"
    BOX = "box"
    SLEEVE = "sleeve"
    FOLDER = "folder"
    STORAGE = "storage"
    DECK_BOX = "deck_box"
    TRADE_BINDER = "trade_binder"
    OTHER = "other"


# Location Schemas
class LocationCreate(BaseModel):
    """Request to create a location."""

    name: str = Field(..., min_length=1, max_length=255, description="Location name")
    description: str | None = Field(None, description="Optional description")
    location_type: LocationType | None = Field(
        None, description="Type of location (binder, box, etc.)"
    )


class LocationUpdate(BaseModel):
    """Request to update a location."""

    name: str | None = Field(None, min_length=1, max_length=255, description="New name")
    description: str | None = Field(None, description="New description")
    location_type: LocationType | None = Field(None, description="New location type")


class LocationResponse(BaseModel):
    """Location response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    library_id: uuid.UUID
    name: str
    description: str | None
    location_type: str | None
    created_at: str
    updated_at: str


class LocationWithStats(LocationResponse):
    """Location with item count."""

    item_count: int


class LocationListResponse(BaseModel):
    """List of locations."""

    locations: list[LocationWithStats]
    total: int


# Item Location Schemas
class ItemLocationUpdate(BaseModel):
    """Request to update item location."""

    location_id: uuid.UUID | None = Field(
        None, description="New location ID (null to unlocate)"
    )


class ItemLocationResponse(BaseModel):
    """Item location response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    catalog_item_id: uuid.UUID
    location_id: uuid.UUID | None
    location_name: str | None


class LocationStatsResponse(BaseModel):
    """Statistics for a location."""

    total_items: int
    total_cards: int
    foil_items: int
