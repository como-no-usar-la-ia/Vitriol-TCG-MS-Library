# Library Service - API HTTP

## Endpoints

### GET /library

Lista los items de la biblioteca del usuario.

**Headers:**
- `X-Tenant-ID`: ID del tenant (opcional, usa default si no se proporciona)
- `X-User-ID`: ID del usuario (opcional, usa default si no se proporciona)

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
```json
{
  "id": "uuid",
  "catalog_card_id": "scryfall-abc123",
  "card_name": "Lightning Bolt",
  "quantity": 5,
  "condition": "lightly_played",
  "language": "en",
  "is_foil": false,
  "created_at": "2026-01-28T10:00:00Z",
  "updated_at": "2026-01-28T11:00:00Z"
}
```

### DELETE /library/items/{id}

Elimina un item de la biblioteca.

**Response:** `204 No Content`

### GET /health

Health check endpoint.

**Response:**
```json
{
  "status": "healthy",
  "service": "library-service"
}
```

## Errores

### 404 Not Found
El item no existe o no pertenece a la biblioteca del usuario.

### 403 Forbidden
El item pertenece a otra biblioteca.

### 422 Unprocessable Entity
Los datos de entrada son inválidos (ej. quantity negativo).

## Documentación Interactiva

- Swagger UI: `http://localhost:8002/docs`
- ReDoc: `http://localhost:8002/redoc`
