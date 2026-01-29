# Library Service - Guía de Tests

## Ejecutar Tests

```bash
cd microservices/library
pytest tests/ -v
```

Con cobertura:

```bash
pytest tests/ -v --cov=src/library_service --cov-report=html
```

## Estructura de Tests

```
tests/
├── conftest.py              # Fixtures compartidas
├── test_repository.py       # Tests de repositorios (14 tests)
├── test_handlers.py         # Tests de handlers (8 tests)
├── test_api.py              # Tests de API HTTP de items (13 tests)
├── test_locations_api.py    # Tests de API HTTP de locations (21 tests)
├── test_advanced_filters.py # Tests de filtros avanzados (5 tests)
├── test_observability.py    # Tests de observabilidad (9 tests)
└── test_nats.py             # Tests de integración NATS (9 tests)
```

**Total: 79 tests pasando**

## Fixtures

### Base Fixtures

```python
@pytest.fixture
async def db_session():
    """Sesión de base de datos para tests."""
    async with get_session_factory()() as session:
        yield session
    await session.rollback()


@pytest.fixture
async def sample_library(db_session):
    """Librería de prueba."""
    library = UserLibrary(
        tenant_id="test-tenant",
        user_id="test-user",
        name="Test Collection",
    )
    db_session.add(library)
    await db_session.flush()
    return library


@pytest.fixture
def mock_nats():
    """Mock de NATS client."""
    with patch("library_service.nats.client.NatsService") as mock:
        yield mock
```

## Tests de Repositorio

### Test: get_or_create_library

```python
async def test_get_or_create_library_creates_new(db_session):
    repo = LibraryRepository(db_session)

    library = await repo.get_or_create_library(
        tenant_id="tenant-1",
        user_id="user-1",
    )

    assert library.tenant_id == "tenant-1"
    assert library.user_id == "user-1"
    assert library.name == "My Collection"
```

### Test: upsert_item_creates

```python
async def test_upsert_item_creates_new(db_session, sample_library):
    repo = LibraryRepository(db_session)

    item, was_created = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=uuid.uuid4(),
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=4,
    )

    assert was_created is True
    assert item.quantity == 4
    assert item.card_name == "Lightning Bolt"
```

### Test: upsert_item_updates

```python
async def test_upsert_item_updates_existing(db_session, sample_library):
    repo = LibraryRepository(db_session)
    catalog_item_id = uuid.uuid4()

    # First insert
    await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=2,
    )

    # Second insert (should update)
    item, was_created = await repo.upsert_item(
        library_id=sample_library.id,
        catalog_item_id=catalog_item_id,
        catalog_card_id="scryfall-123",
        card_name="Lightning Bolt",
        quantity=3,
    )

    assert was_created is False
    assert item.quantity == 5  # 2 + 3
```

## Tests de Handlers

### Test: handle_catalog_resolved

```python
async def test_handle_catalog_resolved_creates_item(db_session):
    handler = CatalogResolvedHandler(db_session)

    event = CatalogResolvedEvent.create(
        tenant_id="tenant-1",
        user_id="user-1",
        payload={
            "batch_id": str(uuid.uuid4()),
            "item_index": 0,
            "raw_text": "Lightning Bolt",
            "quantity": 4,
            "card": {
                "catalog_card_id": "scryfall-123",
                "name": "Lightning Bolt",
            },
            "resolved_at": datetime.now(UTC).isoformat(),
        },
    )

    await handler.handle(event.model_dump_json().encode())

    # Verificar que se creó el item
    repo = LibraryRepository(db_session)
    library = await repo.get_or_create_library("tenant-1", "user-1")
    items, total = await repo.get_items(library_id=library.id)

    assert total == 1
    assert items[0].card_name == "Lightning Bolt"
    assert items[0].quantity == 4
```

### Test: idempotency

```python
async def test_handle_is_idempotent(db_session):
    handler = CatalogResolvedHandler(db_session)
    event_data = {...}

    # Primera vez
    await handler.handle(json.dumps(event_data).encode())
    await db_session.commit()

    # Segunda vez (debe ser idempotente)
    await handler.handle(json.dumps(event_data).encode())
    await db_session.commit()

    # Verificar que no se duplicó
    repo = LibraryRepository(db_session)
    library = await repo.get_or_create_library("tenant-1", "user-1")
    items, total = await repo.get_items(library_id=library.id)

    assert total == 1
```

## Tests de API

### Test: create_item

```python
async def test_create_item(client, db_session):
    response = await client.post(
        "/library/items",
        json={
            "catalog_card_id": "scryfall-123",
            "quantity": 4,
            "condition": "near_mint",
        },
        headers={
            "X-Tenant-ID": "tenant-1",
            "X-User-ID": "user-1",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["catalog_card_id"] == "scryfall-123"
    assert data["quantity"] == 4
```

### Test: list_items_with_filter

```python
async def test_list_items_filters_by_foil(client, db_session):
    # Crear items de prueba
    ...

    response = await client.get(
        "/library?is_foil=true",
        headers={
            "X-Tenant-ID": "tenant-1",
            "X-User-ID": "user-1",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert all(item["is_foil"] for item in data["items"])
```

## Tests de Locations API

### Test: create_location

```python
async def test_create_location(http_client: AsyncClient) -> None:
    response = await http_client.post(
        "/library/locations",
        json={
            "name": "Binder 1",
            "description": "Red binder",
            "location_type": "binder",
        },
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Binder 1"
    assert data["location_type"] == "binder"
```

### Test: update_item_location

```python
async def test_update_item_location(http_client: AsyncClient) -> None:
    # Crear location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Crear item
    item_response = await http_client.post(
        "/library/items",
        json={"catalog_card_id": "lightning-bolt", "quantity": 4},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    # Mover item a location
    response = await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["location_id"] == location["id"]
    assert data["location_name"] == "Binder 1"
```

### Test: delete_location_with_items_fails

```python
async def test_delete_location_with_items_fails(http_client: AsyncClient) -> None:
    # Crear location
    location_response = await http_client.post(
        "/library/locations",
        json={"name": "Binder 1"},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    location = location_response.json()

    # Crear item y mover a location
    item_response = await http_client.post(
        "/library/items",
        json={"catalog_card_id": "lightning-bolt", "quantity": 4},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    item = item_response.json()

    await http_client.put(
        f"/library/items/{item['id']}/location",
        json={"location_id": location["id"]},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    # Intentar eliminar location con items
    response = await http_client.delete(
        f"/library/locations/{location['id']}",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )
    assert response.status_code == 400
    assert "items" in response.json()["detail"].lower()
```

## Tests de Filtros Avanzados

### Test: filter_by_set_code

```python
async def test_filter_by_set_code(http_client: AsyncClient, sample_catalog_item) -> None:
    # Crear items con diferentes set_code
    await http_client.post(
        "/library/items",
        json={"catalog_card_id": "card-1", "quantity": 1},
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    response = await http_client.get(
        "/library?set_code=dmu",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    assert response.status_code == 200
    data = response.json()
    assert all(item["set_code"] == "dmu" for item in data["items"])
```

### Test: filter_by_colors

```python
async def test_filter_by_colors(http_client: AsyncClient) -> None:
    # Crear items con colores
    # ...

    # Filtrar por azules
    response = await http_client.get(
        "/library?colors=U",
        headers={"X-Tenant-ID": "test-tenant", "X-User-ID": "test-user"},
    )

    assert response.status_code == 200
    # Verificar que todos los items son azules
```

## Tests de Observabilidad

### Test: health_check

```python
async def test_health_check(http_client: AsyncClient) -> None:
    response = await http_client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "library-service"
    assert "timestamp" in data
    assert "version" in data
```

### Test: metrics_endpoint

```python
async def test_metrics_endpoint(http_client: AsyncClient) -> None:
    response = await http_client.get("/metrics")

    assert response.status_code == 200
    data = response.json()

    # Verificar estructura
    assert "uptime_seconds" in data
    assert "total_requests" in data
    assert "endpoints" in data
    assert "consumers" in data

    # Verificar que uptime es positivo
    assert data["uptime_seconds"] >= 0
```

### Test: rate_limit_headers_on_success

```python
async def test_rate_limit_headers_on_success(http_client: AsyncClient) -> None:
    response = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": "test-tenant",
            "X-User-ID": "test-user",
        },
    )

    assert response.status_code == 200
    assert "X-RateLimit-Limit" in response.headers
    assert "X-RateLimit-Remaining" in response.headers
    assert "X-RateLimit-Reset" in response.headers

    # Parse valores
    limit = int(response.headers["X-RateLimit-Limit"])
    remaining = int(response.headers["X-RateLimit-Remaining"])

    assert limit > 0
    assert remaining >= 0
```

## Tests de NATS

### Test: consumer_processes_message

```python
async def test_consumer_processes_catalog_resolved(mock_nats):
    # Configurar mock
    mock_msg = Mock()
    mock_msg.data = json.dumps({
        "event_id": str(uuid.uuid4()),
        "event_type": "evt.catalog.resolved.v1",
        ...
    }).encode()

    # Crear consumer
    consumer = CatalogResolvedConsumer(mock_nats)

    # Procesar mensaje
    await consumer._process_message(mock_msg)

    # Verificar
    mock_msg.ack.assert_called_once()
```

## Cobertura Objetivo

- Mínimo 80% cobertura general
- 100% cobertura en:
  - Handlers (lógica crítica)
  - Repositories (acceso a datos)
  - Outbox pattern (fiabilidad)

## Tests de NATS

### Test: consumer_processes_message

```python
async def test_consumer_processes_catalog_resolved(mock_nats):
    # Configurar mock
    mock_msg = Mock()
    mock_msg.data = json.dumps({
        "event_id": str(uuid.uuid4()),
        "event_type": "evt.catalog.resolved.v1",
        ...
    }).encode()

    # Crear consumer
    consumer = CatalogResolvedConsumer(mock_nats)

    # Procesar mensaje
    await consumer._process_message(mock_msg)

    # Verificar
    mock_msg.ack.assert_called_once()
```

### Test: consumer_stops_respectfully

**IMPORTANTE:** Este test debe usar `TimeoutError` para evitar que el bucle se ejecute indefinidamente.

```python
@pytest.mark.asyncio
async def test_consumer_stops_respectfully() -> None:
    from library_service.nats.consumer import CatalogResolvedConsumer

    mock_js = Mock(spec=JetStreamContext)
    mock_sub = Mock()
    # Usar TimeoutError para que el bucle termine limpiamente
    mock_sub.fetch = AsyncMock(side_effect=asyncio.TimeoutError())
    mock_sub.unsubscribe = AsyncMock()

    consumer = CatalogResolvedConsumer(mock_js)
    mock_js.pull_subscribe = AsyncMock(return_value=mock_sub)

    # Iniciar y detener
    task = asyncio.create_task(consumer.start())
    await asyncio.sleep(0.1)
    await consumer.stop()  # <- Usar stop(), no modificar _running directamente
    await asyncio.wait_for(task, timeout=2.0)

    assert consumer._running is False
```

### Errores Comunes en Tests NATS

#### Error 1: Mock sin AsyncMock

```python
# INCORRECTO - causa TypeError: object Mock can't be used in 'await' expression
mock_nc = Mock()
mock_nc.drain = Mock()  # <- No es async

# CORRECTO
mock_nc = Mock()
mock_nc.drain = AsyncMock()  # <- AsyncMock para métodos async
mock_nc.close = AsyncMock()
```

#### Error 2: Side effect incorrecto

```python
# INCORRECTO - causa bucle infinito con sleep(1)
mock_sub.fetch = AsyncMock(side_effect=Exception("Stop"))

# CORRECTO - usa TimeoutError que el consumer maneja
mock_sub.fetch = AsyncMock(side_effect=asyncio.TimeoutError())
```

#### Error 3: Modificar _running directamente

```python
# INCORRECTO - no llama a unsubscribe()
consumer._running = False
await task  # Puede colgar

# CORRECTO - usa el método stop()
await consumer.stop()
await asyncio.wait_for(task, timeout=2.0)
```

## Cobertura Objetivo

- Mínimo 80% cobertura general
- 100% cobertura en:
  - Handlers (lógica crítica)
  - Repositories (acceso a datos)
  - Outbox pattern (fiabilidad)

## Tips para Tests

### Usar pytest-asyncio

```python
@pytest.mark.asyncio
async def test_async_operation():
    result = await some_async_function()
    assert result is not None
```

### Mock de dependencias externas

```python
from unittest.mock import patch, Mock

@patch("library_service.nats.client.nats.connect")
async def test_nats_connection(mock_connect):
    mock_connect.return_value = Mock()
    # Test code here
```

### Limpiar base de datos entre tests

```python
@pytest.fixture(autouse=True)
async def cleanup_db(db_session):
    """Limpia la DB después de cada test."""
    yield
    await db_session.rollback()
```
