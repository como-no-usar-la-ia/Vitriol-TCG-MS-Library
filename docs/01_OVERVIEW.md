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
- **Estado:** ✅ Implementado (CRUD completo + items por location)
- **Tipos:** binder, box, sleeve, folder, storage, deck_box, trade_binder, other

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

## Estado de Implementación

**Última actualización:** 2026-01-28

### Tests Completados ✅

| Categoría | Tests | Estado |
|-----------|-------|--------|
| HTTP API (items) | 13/13 | ✅ 100% pasando |
| HTTP API (locations) | 21/21 | ✅ 100% pasando |
| Handlers | 8/8 | ✅ 100% pasando |
| Repository | 14/14 | ✅ 100% pasando |
| NATS Integration | 9/9 | ✅ 100% pasando |
| Advanced Filters | 5/5 | ✅ 100% pasando |
| Observability | 9/9 | ✅ 100% pasando |
| **TOTAL** | **79/79** | ✅ **100%** |

### Componentes Implementados ✅

| Componente | Estado | Descripción |
|------------|--------|-------------|
| HTTP API (items) | ✅ Completo | Endpoints CRUD completos con tests |
| HTTP API (locations) | ✅ Completo | CRUD locations + items por location |
| Repositories | ✅ Completo | Todas las operaciones con tests |
| NATS Consumer | ✅ Completo | Consume catalog.resolved events |
| NATS DLQ Consumer | ✅ Completo | Monitorea cola de dead letter |
| Outbox Relay | ✅ Completo | Publica eventos reliable |
| Handlers | ✅ Completo | Procesa eventos con idempotencia |
| Test Infrastructure | ✅ Completo | 65/65 tests pasando, DB aislada | |

### Correcciones Aplicadas (2026-01-28)

#### Sesión 1 - Tests NATS
1. **Modelo `ProcessedEvent`** - Agregada `UniqueConstraint(event_id, consumer_name)`
2. **Modelo `OutboxEvent.schema_version`** - Cambiado de `String` a `Integer`
3. **`OutboxRepository.insert()`** - Agregados campos `published` y `failed_attempts`
4. **`ProcessedEventRepository.mark_processed()`** - Agregado campo `id`
5. **`OutboxRelay._publish_pending()`** - Usa `self._session_factory` correctamente
6. **`OutboxRepository.get_unpublished()`** - Conversión de UUID asyncpg
7. **Tests y fixtures** - Valores correctos para schema_version y campos __REDACTADO_AUTH__s

#### Sesión 2 - Todos los Tests
8. **Override de dependencia DB** - Tests API usan DB de pruebas vía `dependency_overrides`
9. **Limpieza de datos entre tests** - `db_session` limpia todas las tablas
10. **UUID válido en test** - `test_handle_accumulates_quantity` corregido

**Ver detalles:**
- [Plan de Correcciones](05_PLAN_CORRECCIONES.md)
- [Problemas de Tests](06_PROBLEMAS_TESTS.md)

### Próximos Pasos

#### ✅ Completados (2026-01-28)

1. **✅ Filtros Avanzados en API**
   - [x] Filtro por rango de precios (min_price, max_price)
   - [x] Filtro por set_code
   - [x] Filtro por colores (MTG: U, W, B, R, G, C)
   - [x] Tests de filtros avanzados

2. **✅ Observabilidad**
   - [x] Endpoint /health con versión y timestamp
   - [x] Endpoint /metrics con métricas de consumo
   - [x] Rate limiting por tenant con sliding window
   - [x] Headers X-RateLimit-* en respuestas

#### Pendientes de Implementar

3. **⏳ BFF API Gateway**
   - [ ] Unified API entry point
   - [ ] Authentication & authorization (JWT)
   - [ ] Request routing

## Tecnologías

- **Python 3.12+**
- **FastAPI** - Framework HTTP
- **SQLAlchemy (async)** - ORM
- **PostgreSQL** - Base de datos
- **NATS JetStream** - Mensajería
- **Pytest** - Testing

## Estructura del Proyecto

```
src/library_service/
├── api/              # Rutas y dependencias HTTP
│   ├── routes.py     # Endpoints de Library (items + locations)
│   ├── schemas.py    # Schemas Pydantic para requests/responses
│   └── dependencies.py # Dependencias de FastAPI
├── db/               # Acceso a datos
│   ├── outbox.py     # Repositorio de outbox
│   ├── processed.py  # Idempotencia
│   └── repository.py # Repositorio principal de Library
├── nats/             # Integración NATS
│   ├── client.py     # Cliente NATS
│   ├── manager.py    # NatsServiceManager
│   ├── consumer.py   # Consumer de catalog.resolved
│   ├── dlq_consumer.py # Consumer de DLQ
│   ├── publisher.py  # Outbox relay
│   └── handlers.py   # Handler de eventos
├── config.py         # Configuración (pydantic-settings)
├── database.py       # Session factory
└── main.py           # Entry point FastAPI
```

## Documentación

- [Integración NATS](03_NATS.md) - Guía completa de NATS
- [Guía de Tests](04_TESTS.md) - Cómo escribir y ejecutar tests
- [API HTTP](02_API.md) - Endpoints disponibles (items + locations)
- [Observabilidad](09_OBSERVABILIDAD.md) - Métricas, rate limiting y health checks ✅ NUEVO
- [Filtros Avanzados](08_FILTROS_AVANZADOS.md) - Filtros por set, colores, precio ✅ COMPLETADO
- [Plan de Correcciones](05_PLAN_CORRECCIONES.md) - Correcciones aplicadas
- [Problemas de Tests](06_PROBLEMAS_TESTS.md) - Problemas y soluciones
- [Plan Locations](07_PLAN_LOCATIONS.md) - Plan de locations ✅ COMPLETADO
