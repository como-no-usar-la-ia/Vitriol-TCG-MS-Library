# Library Service - Integración NATS

## Suscripciones

### Consumer: evt.catalog.resolved.v1

El Library Service consume eventos del Catalog Service cuando una carta es resuelta exitosamente.

**Configuración:**
- **Stream:** `S_EVT`
- **Subject:** `evt.catalog.resolved.v1`
- **Consumer:** `library-service`
- **Max Deliver:** 5 (antes de enviar a DLQ)
- **Ack Wait:** 30 segundos

**Handler:** `CatalogResolvedHandler`

### DLQ Consumer: dlq.evt.catalog.resolved.v1

Monitorea mensajes que fallaron después de max_deliver intentos.

**Configuración:**
- **Stream:** `S_DLQ`
- **Subject:** `dlq.evt.catalog.resolved.v1`
- **Consumer:** `library-service-dlq-monitor`

## Publicaciones

### evt.library.item_added.v1

Publicada cuando se agrega una nueva carta a la biblioteca.

**Payload:**
```json
{
  "item_id": "uuid",
  "catalog_card_id": "scryfall-abc123",
  "card_name": "Lightning Bolt",
  "quantity": 4,
  "condition": "near_mint",
  "is_foil": false,
  "language": "en",
  "batch_id": "uuid",
  "added_at": "2026-01-28T10:00:00Z"
}
```

### evt.library.item_updated.v1

Publicada cuando se modifica una carta existente.

**Payload:**
```json
{
  "item_id": "uuid",
  "catalog_card_id": "scryfall-abc123",
  "card_name": "Lightning Bolt",
  "old_quantity": 2,
  "new_quantity": 5,
  "changes": {
    "quantity": 5
  },
  "updated_at": "2026-01-28T10:00:00Z"
}
```

### evt.library.item_removed.v1

Publicada cuando se elimina una carta de la biblioteca.

**Payload:**
```json
{
  "item_id": "uuid",
  "catalog_card_id": "scryfall-abc123",
  "card_name": "Lightning Bolt",
  "reason": "user_action",
  "previous_quantity": 4,
  "removed_at": "2026-01-28T10:00:00Z"
}
```

## Outbox Relay

El outbox relay publica eventos pendientes a NATS.

**Configuración:**
- **Intervalo:** 5 segundos (configurable via `OUTBOX_RELAY_INTERVAL_SECONDS`)
- **Batch Size:** 50 eventos (configurable via `OUTBOX_RELAY_BATCH_SIZE`)
- **Max Retries:** 3 intentos (configurable via `OUTBOX_RELAY_MAX_RETRIES`)

**Proceso:**
1. Consulta eventos no publicados de `library_outbox_event`
2. Publica cada evento a su subject
3. Marca como publicado o incrementa contador de retries
4. Mueve mensajes con retries >= 5 a `library_outbox_poison`

## CLI Commands

### Iniciar Consumer

```bash
library-service consumer
```

### Iniciar Outbox Relay

```bash
library-service outbox-relay
```

### Iniciar DLQ Consumer

```bash
library-service dlq-consumer
```

## Idempotencia

Todos los eventos se trackean en la tabla `processed_event`:

```python
# Antes de procesar
if await processed_repo.is_processed(event.event_id, "library-service"):
    logger.debug("Event already processed, skipping")
    return

# Después de procesar
await processed_repo.mark_processed(event.event_id, "library-service")
```

## Manejo de Errores

### Retry con Backoff

Los mensajes fallidos se reintentan con un delay de 5 segundos:

```python
await msg.nak(delay=5)
```

### Dead Letter Queue

Después de 5 intentos fallidos, el mensaje se mueve a la DLQ:
- Subject: `dlq.evt.catalog.resolved.v1`
- Stream: `S_DLQ`

### Poison Messages

Eventos del outbox que no pudieron publicarse después de 5 intentos
se mueven a `library_outbox_poison` para investigación.
