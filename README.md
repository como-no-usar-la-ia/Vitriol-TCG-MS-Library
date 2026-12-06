# ⚠️ Archivo educativo — no usar en producción

Este repositorio se publica **tal como quedó**, como parte de la colección
[«Cómo NO usar la IA»](https://github.com/como-no-usar-la-ia): un museo de
anti-patrones sobre lo que ocurre cuando un sistema grande queda en manos de
agentes de IA sin los controles adecuados.

- **No lo uses en producción.** Credenciales, hosts y datos personales fueron
  reemplazados por placeholders, así que lo más probable es que no funcione.
- **Sin soporte ni mantenimiento.** Las ramas y el historial se conservan a propósito.
- Licencia: [AGPL-3.0](LICENSE). Las marcas y los materiales de terceros
  pertenecen a sus dueños.

---

# Library Service

Microservicio para gestionar el inventario personal de cartas de cada usuario.

## Status

**Last Updated:** 2026-02-13
**Tests:** 123/123 passing (100%)

## Responsabilidades

- Mantener la colección de cartas de cada usuario (fuente de verdad)
- Consumir eventos de resolución del Catalog Service
- Publicar eventos cuando la colección cambia
- Proveer API HTTP para gestión manual de la colección
- Auditoría completa de todos los cambios

## Instalación

```bash
cd microservices/library
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Configuración

Copiar `.env.example` a `.env` y configurar las variables:

```bash
cp .env.example .env
```

Variables requeridas:
- `DATABASE_URL`: URL de conexión a PostgreSQL
- `NATS_URL`: URL de conexión a NATS
- `NATS_CLIENT_ID`: Identificador único del cliente (opcional, se genera si no se proporciona)

## Uso

### API HTTP

Iniciar el servidor:

```bash
library-service serve
```

La API estará disponible en `http://localhost:8002`

### NATS Consumer

Consumir eventos del Catalog Service:

```bash
library-service consumer
```

### Outbox Relay

Publicar eventos pendientes a NATS:

```bash
library-service outbox-relay
```

## Tests

Ejecutar todos los tests:

```bash
pytest tests/ -v
```

Con cobertura:

```bash
pytest tests/ -v --cov=src/library_service
```

## API Documentation

La documentación interactiva de la API está disponible en:
- Swagger UI: `http://localhost:8002/docs`
- ReDoc: `http://localhost:8002/redoc`

### Filtros Avanzados (Nuevos)

Los endpoints de listado (`GET /library` y `GET /library/locations/{id}/items`) ahora soportan filtros avanzados que requieren join con el catálogo:

- **`set_code`**: Filtrar por código de set (ej: "dmu", "neo")
- **`colors`**: Filtrar por identidad de color, separados por coma (ej: "U,B" para cartas UB)
  - Colores válidos: W, U, B, R, G, C
- **`min_price`**: Precio mínimo en USD
- **`max_price`**: Precio máximo en USD

**Ejemplos:**
```bash
# Cartas azules de Dominaria United
GET /library?set_code=dmu&colors=U

# Cartas entre $1 y $5
GET /library?min_price=1.00&max_price=5.00
```

## Arquitectura

```
src/library_service/
├── api/              # HTTP API (FastAPI)
├── db/               # Capa de datos (SQLAlchemy)
├── nats/             # Integración NATS
└── services/         # Lógica de negocio
```

## Eventos

### Consumidos
- `evt.catalog.resolved.v1` - Carta resuelta por el Catalog Service

### Producidos
- `evt.library.item_added.v1` - Nueva carta agregada
- `evt.library.item_updated.v1` - Carta modificada
- `evt.library.item_removed.v1` - Carta eliminada

## Documentación

Ver directorio `docs/` para documentación detallada:
- `01_OVERVIEW.md` - Visión general
- `02_API.md` - API endpoints
- `03_NATS.md` - Integración NATS
- `04_TESTS.md` - Guía de tests
- `08_FILTROS_AVANZADOS.md` - Filtros avanzados
- `09_OBSERVABILIDAD.md` - Observabilidad

---

**Version:** 0.1.0 | **Port:** 8002
