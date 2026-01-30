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

**Optimizaciones de CPU:**
- Pausa de 0.01s entre batches cuando hay eventos pendientes
- Pausa configurable cuando no hay eventos (default: 5s)
- Commits atómicos por evento para evitar pérdida de progreso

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

## Optimizaciones de CPU y Memoria

### Consumer y DLQ Consumer

Para evitar "tight loops" que consumen el 100% de CPU, los consumidores implementan pausas estratégicas:

```python
# Consumer principal (consumer.py)
while self._running:
    try:
        messages = await self._subscription.fetch(batch=10, timeout=5)
        for msg in messages:
            if not self._running:
                break
            await self._process_message(msg)
        # Pausa para ceder el event loop
        if not messages:
            await asyncio.sleep(0.1)  # No hay mensajes
        else:
            await asyncio.sleep(0.05)  # Procesamos mensajes
    except asyncio.TimeoutError:
        await asyncio.sleep(0.1)
```

**Configuración:**
- Pausa de 0.05s después de procesar mensajes
- Pausa de 0.1s cuando no hay mensajes (timeout)
- Verificación de `_running` antes de procesar cada mensaje

### Outbox Relay

El outbox relay también implementa pausas para evitar consumo excesivo:

```python
while self._running:
    published = await self._publish_pending()
    if published == 0:
        await asyncio.sleep(self._poll_interval)  # Default: 5s
    else:
        await asyncio.sleep(0.01)  # Pausa corta entre batches
```

**Configuración:**
- `outbox_relay_interval_seconds`: 5.0 (default)
- `outbox_relay_batch_size`: 50 (default)

## Troubleshooting

### El consumer consume 100% de CPU

**Síntoma:** El proceso del consumer consume el 100% de CPU incluso en idle.

**Causa:** Tight loop en el bucle de procesamiento de mensajes.

**Solución:** Verificar que el código tenga las pausas correctas:
```python
# Después de procesar mensajes
if messages:
    await asyncio.sleep(0.05)  # <- ESTO ES CRÍTICO
```

**Verificación:**
```bash
# Revisar el código del consumer
grep -A 5 "for msg in messages" src/library_service/nats/consumer.py
grep -A 5 "for msg in messages" src/library_service/nats/dlq_consumer.py
```

### Tests NATS colgan indefinidamente

**Síntoma:** Los tests de NATS nunca terminan.

**Causas posibles:**
1. Mock sin `AsyncMock` para métodos async
2. Mock sin `side_effect=asyncio.TimeoutError()`
3. Falta de `await consumer.stop()` o `await manager.close()`

**Solución:** Usar mocks correctos:
```python
mock_nc = Mock()
mock_nc.drain = AsyncMock()  # <- AsyncMock para métodos async
mock_nc.close = AsyncMock()

mock_sub.fetch = AsyncMock(side_effect=asyncio.TimeoutError())
```

### Eventos quedan en outbox sin publicarse

**Síntoma:** La tabla `library_outbox_event` tiene muchos eventos con `published = false`.

**Causa:** El outbox relay no está corriendo.

**Verificación:**
```bash
# Consultar eventos pendientes
psql -c "SELECT COUNT(*) FROM library_outbox_event WHERE published = false;"

# Ver errores de publicación
psql -c "SELECT * FROM library_outbox_event WHERE failed_attempts > 0 LIMIT 10;"
```

**Solución:** Iniciar el outbox relay:
```bash
library-service outbox-relay
```

### Base de datos de pruebas no existe

**Síntoma:** Error `asyncpg.exceptions.InvalidCatalogNameError: database "mtcg_test" does not exist`

**Solución:**
```bash
psql -c "CREATE DATABASE mtcg_test;"
```

## Tests

### Ejecutar tests NATS (sin base de datos)

```bash
cd microservices/library
pytest tests/test_nats.py::test_nats_service_manager -v
pytest tests/test_nats.py::test_consumer_stops_respectfully -v
pytest tests/test_nats.py::test_dlq_consumer_stops_respectfully -v
pytest tests/test_nats.py::test_nats_client_generates_unique_id -v
pytest tests/test_nats.py::test_outbox_relay_respects_running_flag -v
```

**Resultado actual:** 9/9 tests pasando ✅

### Ejecutar todos los tests (93 total: 79 unitarios + 14 integración)

**PENDIENTE:** Requiere crear la base de datos `mtcg_test` primero:

```bash
# Crear la base de datos de pruebas
psql -c "CREATE DATABASE mtcg_test;"

# Ejecutar todos los tests
pytest tests/test_nats.py -v
```

**Estado:** 9/9 NATS tests verificados. 79/79 tests unitarios pasando, 14 tests de integración requieren configuración de DB.

```bash
# Primero crear la base de datos de pruebas
psql -c "CREATE DATABASE mtcg_test;"

# Ejecutar todos los tests
pytest tests/ -v
```

## Referencias

- [Plan de correcciones](05_PLAN_CORRECCIONES.md) - Detalle de correcciones aplicadas
- [Guía de tests](04_TESTS.md) - Guía completa de testing
- [Catalog Service NATS](../../catalog/docs/08_NATS.md) - Referencia de implementación
