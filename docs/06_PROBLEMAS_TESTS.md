# Problemas Detectados en Tests - Library Service

**Fecha:** 2026-01-28
**Estado:** ✅ **RESUELTO - 44/44 tests pasando**

---

## Resumen Ejecutivo

Al ejecutar todos los tests del Library Service (no solo NATS), se detectaron 20 tests fallando. Los problemas se clasificaron en 3 categorías principales y **todos fueron resueltos**.

| Categoría | Tests Afectados | Severidad | Estado |
|-----------|----------------|-----------|--------|
| Tablas no creadas en DB de pruebas | 13 (API) | Crítica | ✅ Resuelto |
| Aislamiento de datos entre tests | 6 (Handlers + 1 NATS + 1 Repository) | Alta | ✅ Resuelto |
| Configuración de DB en tests de API | 13 (API) | Alta | ✅ Resuelto |
| UUID inválido en test | 1 (Handler) | Media | ✅ Resuelto |

---

## Soluciones Aplicadas

### Solución 1: Override de Dependencia de DB para Tests de API ✅

**Problema:** Los tests de API usaban la app FastAPI que tenía su propia configuración de DB (no la de pruebas).

**Solución:** Modificar el fixture `http_client` para hacer override de la dependencia `get_db_session`:

```python
@pytest_asyncio.fixture()
async def http_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Create HTTP test client with DB session override."""
    from library_service.api.dependencies import get_db_session

    # Override the DB session dependency for tests
    async def override_get_db_session():
        yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()
```

**Archivo modificado:** `tests/conftest.py:98-115`

---

### Solución 2: Limpieza de Datos Entre Tests ✅

**Problema:** Los datos de tests anteriores quedaban en la DB y causaban `MultipleResultsFound`.

**Solución:** Modificar el fixture `db_session` para limpiar todas las tablas después de cada test:

```python
@pytest_asyncio.fixture()
async def db_session(test_engine) -> AsyncGenerator[AsyncSession, None]:
    """Create database session for tests."""
    async_session = async_sessionmaker(
        test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_session() as session:
        yield session
        # Clean up all data after each test
        await session.rollback()
        # Delete all data from tables in correct order (respecting FKs)
        from library_service.db.models import (
            LibraryItemAudit, LibraryItem, LibraryLocation,
            UserLibrary, OutboxEvent, ProcessedEvent,
        )
        await session.execute(LibraryItemAudit.__table__.delete())
        await session.execute(LibraryItem.__table__.delete())
        await session.execute(LibraryLocation.__table__.delete())
        await session.execute(UserLibrary.__table__.delete())
        await session.execute(OutboxEvent.__table__.delete())
        await session.execute(ProcessedEvent.__table__.delete())
        await session.commit()
```

**Archivo modificado:** `tests/conftest.py:69-95`

---

### Solución 3: UUID Válido en Test ✅

**Problema:** El test `test_handle_accumulates_quantity` creaba un UUID inválido agregando "-2".

**Antes:**
```python
event2["event_id"] = event2["event_id"] + "-2"  # UUID inválido: uuid-2
```

**Después:**
```python
import uuid
event2["event_id"] = str(uuid.uuid4())  # Nuevo UUID válido
event2["payload"]["batch_id"] = str(uuid.uuid4())  # Different batch
```

**Archivo modificado:** `tests/test_handlers.py:92-108`

---

## Resultado Final

### Tests por Archivo

| Archivo | Tests | Estado |
|---------|-------|--------|
| test_api.py | 13/13 | ✅ Todos pasando |
| test_handlers.py | 8/8 | ✅ Todos pasando |
| test_nats.py | 9/9 | ✅ Todos pasando |
| test_repository.py | 14/14 | ✅ Todos pasando |
| **TOTAL** | **44/44** | ✅ **100%** |

### Ejecución Completa

```bash
cd /home/desarrollador/ProyectoMagicTCG/microservices/library
source .venv/bin/activate
pytest tests/ -v
```

**Resultado:**
```
======================== 44 passed, 5 warnings in 7.95s ====================
```

---

## Warnings (No Críticos)

Hay 5 warnings de deprecación que no afectan el funcionamiento:

1. **Pydantic ConfigDict** (en routes.py) - Pydantic V2 migration warning
2. **datetime.utcnow()** (en repository.py) - Usar `datetime.now(UTC)` en su lugar

Estos pueden corregirse en futuras refactorizaciones.

---

## Archivos Modificados

1. **tests/conftest.py** - Override de dependencia DB + limpieza entre tests
2. **tests/test_handlers.py** - UUID válido en test de acumulación

---

## Referencias

- FastAPI dependency overrides: https://fastapi.tiangolo.com/tutorial/testing/dependency-overrides/
- SQLAlchemy testing patterns: https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
- Pytest fixtures: https://docs.pytest.org/en/stable/how-to/fixtures.html
