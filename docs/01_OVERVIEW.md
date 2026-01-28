# Library Service - Visión General

## Responsabilidades

El **Library Service** es la fuente de verdad del inventario personal de cartas de cada usuario.

### Funcionalidades Principales

1. **Gestión de Inventario**
   - Mantener la colección de cartas de cada usuario
   - Soporte para múltiples condiciones (mint, near_mint, etc.)
   - Seguimiento de idioma, foil status, y ubicación física

2. **Integración con Catalog Service**
   - Consume eventos `evt.catalog.resolved.v1`
   - Agrega automáticamente cartas resueltas por el catálogo
   - Publica eventos cuando la colección cambia

3. **API HTTP**
   - Endpoints para consultar la colección
   - Operaciones CRUD para gestión manual
   - Soporte para paginación y filtros

4. **Auditoría**
   - Historial completo de todos los cambios
   - Seguimiento de origen (ingest, manual, API)
   - Valores anteriores y nuevos para cada modificación

## Arquitectura

```
┌─────────────────┐      ┌──────────────────┐      ┌─────────────────┐
│  Ingest Service │ ───> │ Catalog Service  │ ───> │ Library Service │
└─────────────────┘      └──────────────────┘      └─────────────────┘
                                                           │
                                                           ▼
                                                    evt.library.*
                                           (item_added/updated/removed)
```

### Eventos Consumidos

- `evt.catalog.resolved.v1` - Carta resuelta por el Catalog Service

### Eventos Producidos

- `evt.library.item_added.v1` - Nueva carta agregada
- `evt.library.item_updated.v1` - Carta modificada
- `evt.library.item_removed.v1` - Carta eliminada

## Modelos de Datos

### UserLibrary
Biblioteca de un usuario. Una por (tenant_id, user_id).

### LibraryLocation
Ubicaciones físicas dentro de una biblioteca (binders, cajas, etc.).

### LibraryItem
Carta individual en la colección. La unicidad se define por:
- library_id
- catalog_item_id
- condition
- language
- is_foil
- location_id

### LibraryItemAudit
Historial de cambios para auditoría.

## Patrón Outbox

Todas las operaciones que generan eventos usan el patrón outbox:

1. Escribir cambios a la base de datos
2. Insertar evento en outbox (misma transacción)
3. Outbox relay publica eventos a NATS

Esto garantiza que los eventos se publican exactamente una vez.

## Idempotencia

Todo consumo de eventos verifica duplicados usando la tabla `processed_event`:

```python
if await processed_repo.is_processed(event.event_id, "library-service"):
    return  # Ya fue procesado
```

## Multi-tenancy

Todas las consultas filtran por `tenant_id` para aislar datos entre tenants.
