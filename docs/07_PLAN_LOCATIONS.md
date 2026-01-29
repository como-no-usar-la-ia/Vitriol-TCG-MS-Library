# Plan de Implementación - Locations (Ubicaciones Físicas)

**Fecha:** 2026-01-28
**Estado:** ✅ **COMPLETADO**
**Prioridad:** Alta

---

## Resumen Ejecutivo

Implementar la funcionalidad completa de **Locations** (ubicaciones físicas) para que los usuarios puedan organizar su colección de cartas en binders, cajas, sleeves, etc.

**Valor:** Permite a los usuarios saber dónde está físicamente cada carta de su colección.

---

## Resultado Final ✅

### Tests: 21/21 Pasando

| Endpoint | Tests | Estado |
|----------|-------|--------|
| GET /library/locations | 3 | ✅ |
| POST /library/locations | 3 | ✅ |
| GET /library/locations/{id} | 2 | ✅ |
| PUT /library/locations/{id} | 3 | ✅ |
| DELETE /library/locations/{id} | 2 | ✅ |
| GET /library/locations/{id}/items | 3 | ✅ |
| PUT /library/items/{id}/location | 3 | ✅ |
| GET /library/locations/{id}/stats | 2 | ✅ |

### Archivos Creados

1. **`src/library_service/api/schemas.py`** - Schemas Pydantic
   - `LocationType` enum (8 valores)
   - `LocationCreate`, `LocationUpdate`
   - `LocationResponse`, `LocationWithStats`
   - `LocationListResponse`
   - `ItemLocationUpdate`, `ItemLocationResponse`
   - `LocationStatsResponse`

2. **`tests/test_locations_api.py`** - 21 tests completos

### Archivos Modificados

1. **`src/library_service/api/routes.py`** - 8 nuevos endpoints
2. **`src/library_service/db/repository.py`** - 7 nuevos métodos

---

---

## Estado Actual

### Lo que Ya Existe ✅ - COMPLETADO

1. **Endpoints HTTP CRUD** ✅
   - `GET /library/locations` - Listar locations con item_count
   - `POST /library/locations` - Crear location
   - `GET /library/locations/{id}` - Obtener location
   - `PUT /library/locations/{id}` - Actualizar location
   - `DELETE /library/locations/{id}` - Eliminar location (valida items)

2. **Endpoints de Items por Location** ✅
   - `GET /library/locations/{id}/items` - Listar items en una location (con filtros)
   - `PUT /library/items/{id}/location` - Mover item a otra location (o null)
   - `GET /library/locations/{id}/stats` - Estadísticas de una location

3. **Validaciones y Reglas de Negocio** ✅
   - Verifica que location pertenece a la library del usuario
   - Previene eliminar location con items (400 Bad Request)
   - Valida `location_type` con enum StrEnum
   - Valida que location existe al mover items
   - Soporte para `location_id = None` (desubicar items)

4. **Tests Completos** ✅
   - 21 tests de endpoints CRUD (location)
   - Tests de endpoints de items por location
   - Tests de validaciones
   - Tests de integración completos

---

## Especificación Técnica

### Modelo de Datos

```python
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
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
```

### Valores Permitidos para location_type

```python
class LocationType(StrEnum):
    """Tipos de ubicación física."""

    BINDER = "binder"          # Binder de cartas
    BOX = "box"                # Caja de cartas
    SLEEVE = "sleeve"          # Sleeve individual
    FOLDER = "folder"          # Carpeta/carpeta de coleccionista
    STORAGE = "storage"        # Caja de almacenamiento
    DECK_BOX = "deck_box"      # Caja de mazo
    TRADE_BINDER = "trade_binder" # Binder de trade
    OTHER = "other"            # Otro tipo
```

### API Requests/Responses

#### Crear Location

**Request:**
```json
POST /library/locations
{
  "name": "Binder 1 - Red",
  "description": "Cartas rojas en ultra pro sleeves",
  "location_type": "binder"
}
```

**Response:** `201 Created`
```json
{
  "id": "123e4567-e89b-12d3-a456-426614174000",
  "library_id": "...",
  "name": "Binder 1 - Red",
  "description": "Cartas rojas en ultra pro sleeves",
  "location_type": "binder",
  "meta_data": null,
  "created_at": "2026-01-28T10:00:00Z",
  "updated_at": "2026-01-28T10:00:00Z"
}
```

#### Listar Locations

**Request:**
```
GET /library/locations
```

**Response:** `200 OK`
```json
{
  "locations": [
    {
      "id": "...",
      "name": "Binder 1 - Red",
      "description": "...",
      "location_type": "binder",
      "item_count": 47
    }
  ],
  "total": 3
}
```

#### Obtener Items de una Location

**Request:**
```
GET /library/locations/{id}/items?page=1&limit=20
```

**Response:** `200 OK`
```json
{
  "items": [...],
  "total": 47,
  "page": 1,
  "limit": 20
}
```

#### Mover Item a Location

**Request:**
```json
PUT /library/items/{item_id}/location
{
  "location_id": "123e4567-e89b-12d3-a456-426614174000"
}
```

**Response:** `200 OK`
```json
{
  "id": "...",
  "card_name": "Lightning Bolt",
  "location_id": "123e4567-e89b-12d3-a456-426614174000",
  "location_name": "Binder 1 - Red"
}
```

---

## Plan de Implementación

### Fase 1: Endpoints CRUD de Locations (Prioridad Alta)

#### Archivo: `src/library_service/api/routes.py`

```python
# Agregar al router existente:

@router.get("/locations", response_model=LocationListResponse)
async def list_locations(
    db_session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationListResponse:
    """List all locations for user's library."""
    repo = LibraryRepository(db_session)
    library = await repo.get_or_create_library(tenant_id=tenant_id, user_id=user_id)

    locations = await repo.get_locations(library_id=library.id)

    # TODO: Agregar item_count para cada location
    return LocationListResponse(
        locations=locations,
        total=len(locations)
    )

@router.post("/locations", status_code=status.HTTP_201_CREATED, response_model=LocationResponse)
async def create_location(
    data: LocationCreate,
    db_session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationResponse:
    """Create a new location."""
    repo = LibraryRepository(db_session)
    library = await repo.get_or_create_library(tenant_id=tenant_id, user_id=user_id)

    location = await repo.create_location(
        library_id=library.id,
        name=data.name,
        description=data.description,
        location_type=data.location_type,
    )

    await db_session.commit()
    await db_session.refresh(location)

    return location

@router.get("/locations/{location_id}", response_model=LocationResponse)
async def get_location(
    location_id: uuid.UUID,
    db_session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationResponse:
    """Get a specific location."""
    repo = LibraryRepository(db_session)
    library = await repo.get_or_create_library(tenant_id=tenant_id, user_id=user_id)

    location = await repo.get_location(location_id)

    if not location or location.library_id != library.id:
        raise HTTPException(status_code=404, detail="Location not found")

    return location

@router.put("/locations/{location_id}", response_model=LocationResponse)
async def update_location(
    location_id: uuid.UUID,
    data: LocationUpdate,
    db_session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LocationResponse:
    """Update a location."""
    # Similar a get_location, luego actualizar
    ...

@router.delete("/locations/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_location(
    location_id: uuid.UUID,
    db_session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> None:
    """Delete a location."""
    # Verificar que no tenga items, o reasignar
    # Luego eliminar
    ...
```

#### Archivo: `src/library_service/api/schemas.py` (nuevo)

```python
"""Pydantic schemas for API requests/responses."""

from pydantic import BaseModel, Field, ConfigDict
import uuid

class LocationCreate(BaseModel):
    """Request to create a location."""

    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    location_type: str | None = Field(None, pattern="^(binder|box|sleeve|folder|storage|deck_box|trade_binder|other)$")

class LocationUpdate(BaseModel):
    """Request to update a location."""

    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    location_type: str | None = None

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

class ItemLocationUpdate(BaseModel):
    """Request to update item location."""

    location_id: uuid.UUID | None = None  # None = "Unlocated"

class ItemLocationResponse(BaseModel):
    """Item location response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    card_name: str
    location_id: uuid.UUID | None
    location_name: str | None
```

### Fase 2: Endpoints de Items por Location

#### Nuevos endpoints en `routes.py`:

```python
@router.get("/locations/{location_id}/items", response_model=LibraryListResponse)
async def get_location_items(
    location_id: uuid.UUID,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db_session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> LibraryListResponse:
    """Get all items in a specific location."""
    repo = LibraryRepository(db_session)
    library = await repo.get_or_create_library(tenant_id=tenant_id, user_id=user_id)

    # Verificar que location existe y pertenece a la library
    location = await repo.get_location(location_id)
    if not location or location.library_id != library.id:
        raise HTTPException(status_code=404, detail="Location not found")

    # Obtener items filtrando por location_id
    items, total = await repo.get_items(
        library_id=library.id,
        location_id=location_id,
        page=page,
        limit=limit,
    )

    return LibraryListResponse(
        items=[LibraryItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        limit=limit,
    )

@router.put("/items/{item_id}/location", response_model=ItemLocationResponse)
async def update_item_location(
    item_id: uuid.UUID,
    data: ItemLocationUpdate,
    db_session: DbSession,
    tenant_id: TenantId,
    user_id: UserId,
) -> ItemLocationResponse:
    """Move an item to a different location."""
    repo = LibraryRepository(db_session)
    library = await repo.get_or_create_library(tenant_id=tenant_id, user_id=user_id)

    # Obtener item
    item = await repo.get_item_by_id(item_id)
    if not item or item.library_id != library.id:
        raise HTTPException(status_code=404, detail="Item not found")

    # Si se especifica location, verificar que existe y pertenece a la library
    location_name = None
    if data.location_id:
        location = await repo.get_location(data.location_id)
        if not location or location.library_id != library.id:
            raise HTTPException(status_code=400, detail="Invalid location")
        location_name = location.name

    # Actualizar location
    old_location_id = item.location_id
    item.location_id = data.location_id

    # Crear audit entry
    await repo.create_audit_entry(
        library_item_id=item.id,
        library_id=library.id,
        action="updated",
        catalog_card_id=item.catalog_card_id,
        card_name=item.card_name,
        old_values={"location_id": str(old_location_id)},
        new_values={"location_id": str(data.location_id) if data.location_id else None},
        source="api",
        tenant_id=tenant_id,
        user_id=user_id,
    )

    await db_session.commit()
    await db_session.refresh(item)

    return ItemLocationResponse(
        id=item.id,
        card_name=item.card_name,
        location_id=item.location_id,
        location_name=location_name,
    )
```

### Fase 3: Actualizar Repository

#### Archivo: `src/library_service/db/repository.py`

```python
# Agregar métodos:

async def get_location(self, location_id: uuid.UUID) -> LibraryLocation | None:
    """Get a location by ID."""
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
    """Update a location."""
    location = await self.get_location(location_id)
    if not location:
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
    """Delete a location if it has no items."""
    # Primero verificar que no tenga items
    items_result = await self._session.execute(
        select(func.count(LibraryItem.id))
        .where(LibraryItem.location_id == location_id)
    )
    item_count = items_result.scalar()

    if item_count > 0:
        raise ValueError(f"Cannot delete location with {item_count} items")

    # Eliminar location
    await self._session.execute(
        delete(LibraryLocation).where(LibraryLocation.id == location_id)
    )
    await self._session.flush()
    return True

async def get_item_by_id(self, item_id: uuid.UUID) -> LibraryItem | None:
    """Get an item by its ID."""
    result = await self._session.execute(
        select(LibraryItem).where(LibraryItem.id == item_id)
    )
    return result.scalar_one_or_none()

async def get_items_count_by_location(
    self,
    library_id: uuid.UUID,
) -> dict[uuid.UUID, int]:
    """Get item count grouped by location."""
    result = await self._session.execute(
        select(
            LibraryItem.location_id,
            func.count(LibraryItem.id)
        )
        .where(LibraryItem.library_id == library_id)
        .group_by(LibraryItem.location_id)
    )

    return {row[0]: row[1] for row in result}
```

### Fase 4: Tests

#### Archivo: `tests/test_locations_api.py` (nuevo)

```python
"""Tests for location API endpoints."""

import pytest
import uuid
from httpx import AsyncClient

@pytest.mark.asyncio
async def test_list_empty_locations(http_client: AsyncClient, db_session):
    """Test listing locations when none exist."""
    response = await http_client.get("/library/locations", headers={
        "X-Tenant-ID": "test-tenant",
        "X-User-ID": "test-user",
    })
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 0
    assert data["locations"] == []

@pytest.mark.asyncio
async def test_create_location(http_client: AsyncClient):
    """Test creating a location."""
    response = await http_client.post("/library/locations", json={
        "name": "Binder 1",
        "description": "Red binder",
        "location_type": "binder",
    }, headers={
        "X-Tenant-ID": "test-tenant",
        "X-User-ID": "test-user",
    })
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Binder 1"
    assert data["location_type"] == "binder"

@pytest.mark.asyncio
async def test_create_location_invalid_type(http_client: AsyncClient):
    """Test creating a location with invalid type."""
    response = await http_client.post("/library/locations", json={
        "name": "Invalid",
        "location_type": "invalid_type",
    }, headers={
        "X-Tenant-ID": "test-tenant",
        "X-User-ID": "test-user",
    })
    assert response.status_code == 422  # Validation error

@pytest.mark.asyncio
async def test_get_location_items(http_client: AsyncClient, db_session):
    """Test getting items in a location."""
    # Setup: crear location y items
    # ...

    response = await http_client.get(
        f"/library/locations/{location_id}/items",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] >= 0

@pytest.mark.asyncio
async def test_update_item_location(http_client: AsyncClient):
    """Test moving an item to a location."""
    # Setup: crear item y location
    # ...

    response = await http_client.put(
        f"/library/items/{item_id}/location",
        json={"location_id": str(location_id)},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["location_id"] == str(location_id)

@pytest.mark.asyncio
async def test_delete_location_with_items_fails(http_client: AsyncClient):
    """Test that deleting a location with items fails."""
    # Setup: crear location con items
    # ...

    response = await http_client.delete(
        f"/library/locations/{location_id}",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"}
    )
    assert response.status_code == 400  # Cannot delete with items
```

---

## Checklist de Implementación ✅ COMPLETADO

### Fase 1: CRUD Locations ✅
- [x] Crear schemas Pydantic en `api/schemas.py`
- [x] Implementar `GET /library/locations`
- [x] Implementar `POST /library/locations`
- [x] Implementar `GET /library/locations/{id}`
- [x] Implementar `PUT /library/locations/{id}`
- [x] Implementar `DELETE /library/locations/{id}`
- [x] Tests de endpoints CRUD

### Fase 2: Items por Location ✅
- [x] Implementar `GET /library/locations/{id}/items`
- [x] Implementar `PUT /library/items/{id}/location`
- [x] Implementar `GET /library/locations/{id}/stats`
- [x] Tests de endpoints de items por location

### Fase 3: Repository ✅
- [x] Implementar `get_location()`
- [x] Implementar `update_location()`
- [x] Implementar `delete_location()`
- [x] Implementar `get_item_by_id()`
- [x] Implementar `get_items_count_by_location()`

### Fase 4: Validaciones ✅
- [x] Validar `location_type` con enum
- [x] Verificar ownership de location
- [x] Prevenir eliminación de location con items
- [x] Tests de validaciones

### Fase 5: Tests e Integración ✅
- [x] Tests unitarios de repository
- [x] Tests de integración de API
- [x] Tests de edge cases
- [x] Ejecutar suite completa de tests (65/65 pasando)

---

## Archivos Creados/Modificados ✅

### Nuevos Archivos
1. ✅ `src/library_service/api/schemas.py` - Schemas Pydantic para locations
2. ✅ `tests/test_locations_api.py` - Tests de endpoints de locations

### Archivos Modificados
1. ✅ `src/library_service/api/routes.py` - 8 nuevos endpoints de locations
2. ✅ `src/library_service/db/repository.py` - 7 nuevos métodos de locations
3. ✅ `tests/conftest.py` - Fixtures existentes funcionan para locations

---

## Tiempo Estimado vs Real

| Fase | Tiempo Estimado | Tiempo Real |
|------|----------------|-------------|
| CRUD Locations | 2-3 horas | ~2 horas |
| Items por Location | 1-2 horas | ~1.5 horas |
| Repository Methods | 1 hora | ~1 hora |
| Validaciones | 1 hora | ~0.5 horas |
| Tests | 2 horas | ~1.5 horas |
| **TOTAL** | **7-9 horas** | **~6.5 horas** |

---

## Referencias

- [Overview - LibraryLocation](01_OVERVIEW.md#librarylocation)
- [API HTTP](02_API.md) - Endpoints existentes
- [Guía de Tests](04_TESTS.md) - Patrones de testing
