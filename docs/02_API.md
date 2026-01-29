# Library Service - API HTTP

## Headers de Autenticación

Todos los endpoints requieren los siguientes headers:

- `X-Tenant-ID`: ID del tenant (opcional, usa default si no se proporciona)
- `X-User-ID`: ID del usuario (opcional, usa default si no se proporciona)

---

## Endpoints de Items

### GET /library

Lista los items de la biblioteca del usuario.

**Query Parameters:**
- `page`: Número de página (default: 1)
- `limit`: Items por página (default: 50, max: 100)
- `search`: Buscar por nombre de carta (opcional)
- `condition`: Filtrar por condición (mint, near_mint, etc.)
- `is_foil`: Filtrar por foil status (true/false)

**Advanced Filters (requieren datos del catálogo):**
- `set_code`: Filtrar por código de set (ej: "dmu", "neo", "one")
- `colors`: Filtrar por identidad de color, separados por coma (ej: "U,B" para cartas UB)
  - Colores válidos: W (blanco), U (azul), B (negro), R (rojo), G (verde), C (incoloro)
- `min_price`: Filtrar por precio mínimo en USD (ej: "1.00")
- `max_price`: Filtrar por precio máximo en USD (ej: "10.00")

**Ejemplos:**
```bash
# Cartas del set Dominaria United
GET /library?set_code=dmu

# Cartas azules y negras (UB)
GET /library?colors=U,B

# Cartas entre $1 y $5
GET /library?min_price=1.00&max_price=5.00

# Combinar filtros
GET /library?set_code=neo&colors=U&min_price=2.00
```

**Response:**
```json
{
  "items": [
    {
      "id": "uuid",
      "catalog_card_id": "scryfall-abc123",
      "card_name": "Lightning Bolt",
      "quantity": 4,
      "condition": "near_mint",
      "language": "en",
      "is_foil": false,
      "created_at": "2026-01-28T10:00:00Z",
      "updated_at": "2026-01-28T10:00:00Z"
    }
  ],
  "total": 150,
  "page": 1,
  "limit": 50
}
```

### GET /library/stats

Obtiene estadísticas de la biblioteca.

**Response:**
```json
{
  "total_items": 100,
  "total_cards": 450,
  "foil_items": 15
}
```

### POST /library/items

Agrega una nueva carta a la biblioteca.

**Body:**
```json
{
  "catalog_card_id": "scryfall-abc123",
  "quantity": 4,
  "condition": "near_mint",
  "language": "en",
  "is_foil": false
}
```

**Response:** `201 Created`
```json
{
  "id": "uuid",
  "catalog_card_id": "scryfall-abc123",
  "card_name": "Lightning Bolt",
  "quantity": 4,
  "condition": "near_mint",
  "language": "en",
  "is_foil": false,
  "created_at": "2026-01-28T10:00:00Z",
  "updated_at": "2026-01-28T10:00:00Z"
}
```

### GET /library/items/{id}

Obtiene un item específico.

**Response:** `200 OK`
```json
{
  "id": "uuid",
  "catalog_card_id": "scryfall-abc123",
  "card_name": "Lightning Bolt",
  "quantity": 4,
  "condition": "near_mint",
  "language": "en",
  "is_foil": false,
  "created_at": "2026-01-28T10:00:00Z",
  "updated_at": "2026-01-28T10:00:00Z"
}
```

### PATCH /library/items/{id}

Actualiza un item existente.

**Body:**
```json
{
  "quantity": 5,
  "condition": "lightly_played"
}
```

**Response:** `200 OK`

### DELETE /library/items/{id}

Elimina un item de la biblioteca.

**Response:** `204 No Content`

### PUT /library/items/{id}/location

Mueve un item a una ubicación física.

**Body:**
```json
{
  "location_id": "uuid-or-null"
}
```

**Response:** `200 OK`
```json
{
  "id": "uuid",
  "card_name": "Lightning Bolt",
  "location_id": "uuid-of-location",
  "location_name": "Binder 1 - Red"
}
```

---

## Endpoints de Locations

### GET /library/locations

Lista todas las ubicaciones físicas de la biblioteca.

**Response:**
```json
{
  "locations": [
    {
      "id": "uuid",
      "library_id": "uuid",
      "name": "Binder 1 - Red",
      "description": "Red cards in ultra pro sleeves",
      "location_type": "binder",
      "item_count": 47,
      "created_at": "2026-01-28T10:00:00Z",
      "updated_at": "2026-01-28T10:00:00Z"
    }
  ],
  "total": 3
}
```

### POST /library/locations

Crea una nueva ubicación física.

**Body:**
```json
{
  "name": "Binder 1 - Red",
  "description": "Red cards in ultra pro sleeves",
  "location_type": "binder"
}
```

**Valores válidos para `location_type`: `binder`, `box`, `sleeve`, `folder`, `storage`, `deck_box`, `trade_binder`, `other`

**Response:** `201 Created`
```json
{
  "id": "uuid",
  "library_id": "uuid",
  "name": "Binder 1 - Red",
  "description": "Red cards in ultra pro sleeves",
  "location_type": "binder",
  "created_at": "2026-01-28T10:00:00Z",
  "updated_at": "2026-01-28T10:00:00Z"
}
```

### GET /library/locations/{id}

Obtiene una ubicación específica.

**Response:** `200 OK`
```json
{
  "id": "uuid",
  "library_id": "uuid",
  "name": "Binder 1 - Red",
  "description": "Red cards in ultra pro sleeves",
  "location_type": "binder",
  "created_at": "2026-01-28T10:00:00Z",
  "updated_at": "2026-01-28T10:00:00Z"
}
```

### PUT /library/locations/{id}

Actualiza una ubicación.

**Body:**
```json
{
  "name": "Binder 1 - Blue",
  "description": "Blue cards binder",
  "location_type": "binder"
}
```

**Response:** `200 OK`

### DELETE /library/locations/{id}

Elimina una ubicación (solo si no tiene items).

**Response:** `204 No Content`

**Error:** `400 Bad Request` si la ubicación tiene items asignados.

### GET /library/locations/{id}/items

Obtiene todos los items en una ubicación específica.

**Query Parameters:**
- `page`: Número de página (default: 1)
- `limit`: Items por página (default: 50, max: 100)
- `search`: Buscar por nombre de carta (opcional)
- `condition`: Filtrar por condición (mint, near_mint, etc.)
- `is_foil`: Filtrar por foil status (true/false)

**Response:**
```json
{
  "items": [
    {
      "id": "uuid",
      "catalog_card_id": "scryfall-abc123",
      "card_name": "Lightning Bolt",
      "quantity": 4,
      "condition": "near_mint",
      "language": "en",
      "is_foil": false,
      "created_at": "2026-01-28T10:00:00Z",
      "updated_at": "2026-01-28T10:00:00Z"
    }
  ],
  "total": 47,
  "page": 1,
  "limit": 50
}
```

### GET /library/locations/{id}/stats

Obtiene estadísticas de una ubicación específica.

**Response:**
```json
{
  "total_items": 15,
  "total_cards": 47,
  "foil_items": 3
}
```

---

## Health Check & Observability

### GET /health

Health check endpoint con información detallada del servicio.

**Response:**
```json
{
  "status": "healthy",
  "service": "library-service",
  "version": "0.1.0",
  "timestamp": "2026-01-28T12:00:00Z"
}
```

### GET /metrics

Endpoint de métricas para monitoreo del servicio.

**Response:**
```json
{
  "uptime_seconds": 3600.5,
  "total_requests": 1250,
  "endpoints": {
    "GET /library": {
      "count": 450,
      "avg_latency_ms": 45.2,
      "status_codes": {
        "200": 420,
        "400": 25,
        "404": 5
      }
    },
    "POST /library/items": {
      "count": 150,
      "avg_latency_ms": 85.3,
      "status_codes": {
        "201": 145,
        "422": 5
      }
    }
  },
  "consumers": {
    "catalog-resolved-consumer": {
      "stream_name": "S_EVT",
      "consumer_name": "library-catalog-resolved",
      "subject": "evt.catalog.resolved.v1",
      "messages_processed": 1250,
      "messages_failed": 12,
      "last_processed_at": "2026-01-28T11:58:30Z",
      "oldest_message_age_seconds": 0.5,
      "is_running": true
    }
  }
}
```

---

## Rate Limiting

Todos los endpoints HTTP están protegidos por rate limiting por tenant.

### Headers de Rate Limit

Cada respuesta incluye los siguientes headers:

- `X-RateLimit-Limit`: Número máximo de requests permitidas en la ventana
- `X-RateLimit-Remaining`: Requests restantes en la ventana actual
- `X-RateLimit-Reset`: Timestamp ISO cuando se resetea la ventana

### Configuración

La configuración por defecto es:
- **60 requests por minuto** por tenant
- **Burst allowance**: 10 requests extra permitidos
- **Ventana**: Sliding window de 1 minuto

### Ejemplo de Response con Rate Limit Headers

```http
HTTP/1.1 200 OK
X-RateLimit-Limit: 60
X-RateLimit-Remaining: 55
X-RateLimit-Reset: 2026-01-28T12:01:00Z
Content-Type: application/json
```

### Respuesta 429 (Rate Limit Exceeded)

Cuando se excede el rate limit:

**Response:** `429 Too Many Requests`
```json
{
  "detail": "Rate limit exceeded"
}
```

**Headers adicionales:**
- `Retry-After`: Segundos a esperar antes del próximo request

---

## Errores

### 400 Bad Request
- La ubicación tiene items y no puede ser eliminada
- Location ID inválido al mover un item

### 403 Forbidden
- El item pertenece a otra biblioteca
- La ubicación pertenece a otra biblioteca

### 404 Not Found
- El item no existe
- La ubicación no existe

### 422 Unprocessable Entity
- Los datos de entrada son inválidos (ej. quantity negativo, location_type inválido)

---

## Documentación Interactiva

- Swagger UI: `http://localhost:8002/docs`
- ReDoc: `http://localhost:8002/redoc`
