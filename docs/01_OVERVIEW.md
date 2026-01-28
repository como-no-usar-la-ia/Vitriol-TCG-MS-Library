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

## Estado de Implementación

**Última actualización:** 2026-01-28

### Componentes Implementados ✅

| Componente | Estado | Tests |
|------------|--------|-------|
| HTTP API | ✅ Completo | 3/3 tests pasando |
| Repositories | ✅ Completo | Todos los tests pasan |
| NATS Consumer | ✅ Completo | 2/2 tests pasando (sin DB) |
| NATS DLQ Consumer | ✅ Completo | 1/1 test pasando (sin DB) |
| Outbox Relay | ✅ Completo | 1/1 test pasando (sin DB) |
| Handlers | ✅ Completo | Idempotencia implementada |
| **Total NATS Tests** | ⏳ | **5/9 verificados** (4 requieren DB para validar) |

### Correcciones Aplicadas (2026-01-28)

Se corrigieron problemas de "tight loops" que causaban consumo de 100% CPU:

1. **DLQ Consumer:** Agregada pausa de 0.05s después de procesar mensajes
2. **Main Consumer:** Agregada pausa de 0.05s después de procesar mensajes
3. **Tests:** Corregidos mocks para usar `AsyncMock` correctamente

**Ver detalle:** [Plan de Correcciones](05_PLAN_CORRECCIONES.md)

### Próximos Pasos

1. Completar implementación de locations
2. Implementar filtros avanzados en API
3. Agregar métricas de consumer lag
4. Implementar rate limiting por tenant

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
│   ├── routes.py     # Endpoints de Library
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
├── services/         # Lógica de negocio
│   └── library.py    # LibraryService
├── config.py         # Configuración (pydantic-settings)
├── database.py       # Session factory
└── main.py           # Entry point FastAPI
```

## Documentación

- [Integración NATS](03_NATS.md) - Guía completa de NATS
- [Guía de Tests](04_TESTS.md) - Cómo escribir y ejecutar tests
- [Plan de Correcciones](05_PLAN_CORRECCIONES.md) - Correcciones aplicadas
- [API HTTP](02_API.md) - Endpoints disponibles
