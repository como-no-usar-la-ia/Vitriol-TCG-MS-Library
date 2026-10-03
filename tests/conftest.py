"""Pytest configuration and fixtures for Library Service tests."""

import asyncio
import os
import uuid
from collections.abc import AsyncGenerator, Generator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from library_service.config import Settings
from library_service.db.models import UserLibrary
from library_service.main import app


# Helper function to check if catalog is available
def catalog_available() -> bool:
    """Check if catalog service models are available."""
    try:
        import catalog_service.db.models  # noqa: F401
        return True
    except ImportError:
        return False


# Custom skip marker for catalog-dependent tests
catalog_required = pytest.mark.skipif(
    not catalog_available(),
    reason="catalog-service not installed or not available"
)

# Test database URL
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://__REDACTADO_URL_CON_CREDENCIAL_DE_MICROSERVICES_SEAR__@localhost:5432/mtcg_test"
)
TEST_NATS_URL = os.environ.get("TEST_NATS_URL", "__REDACTADO_NATS_USER_PASS__//localhost:4223")


@pytest.fixture(scope="session")
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Get test settings."""
    return Settings(
        database_url=TEST_DATABASE_URL,
        nats_url=TEST_NATS_URL,
        nats_client_id="test-library-service",
        api_host="127.0.0.1",
        api_port=8002,
        log_level="WARNING",  # Reduce noise in tests
    )


@pytest_asyncio.fixture(scope="session")
async def test_engine(test_settings: Settings):
    """Create test database engine."""
    engine = create_async_engine(
        test_settings.database_url,
        echo=False,
        poolclass=NullPool,
    )

    # CI levanta un contenedor postgres fresco sin schema (el local ya lo
    # tiene via las migraciones de infra/alembic, "make alembic-upgrade-test").
    # create_all es idempotente (checkfirst): crea solo lo que falta y en el
    # entorno local no cambia nada.
    from sqlalchemy import text

    from mtcg_common.db.models import Base

    async with engine.begin() as conn:
        # Los defaults de las PKs usan uuid_generate_v4() (extension
        # uuid-ossp, la crea la migracion inicial de infra/alembic en los
        # entornos existentes; el postgres de CI nace sin ella).
        await conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
        await conn.run_sync(Base.metadata.create_all)
        # Defaults de DB que la migracion inicial crea (server_default)
        # pero el modelo Tenant no expresa: los fixtures insertan tenants
        # por SQL crudo sin esas columnas y dependen del default.
        for stmt in (
            "ALTER TABLE tenant ALTER COLUMN settings SET DEFAULT '{}'::jsonb",
            "ALTER TABLE tenant ALTER COLUMN created_at SET DEFAULT now()",
            "ALTER TABLE tenant ALTER COLUMN updated_at SET DEFAULT now()",
        ):
            await conn.execute(text(stmt))

    yield engine

    # Don't drop tables - schema is managed by SQL migrations
    # Just dispose the engine connection pool
    await engine.dispose()


@pytest_asyncio.fixture()
async def db_session(
    test_engine,
) -> AsyncGenerator[AsyncSession, None]:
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
        from sqlalchemy import text

        from library_service.db.models import (
            LibraryItem,
            LibraryItemAudit,
            LibraryLocation,
            OutboxEvent,
            ProcessedEvent,
            UserLibrary,
        )

        # Clean up test data in correct FK order
        # Don't delete from game/tenant - they have seed data with FK refs from game_format
        await session.execute(LibraryItemAudit.__table__.delete())
        await session.execute(LibraryItem.__table__.delete())
        await session.execute(LibraryLocation.__table__.delete())
        await session.execute(UserLibrary.__table__.delete())
        await session.execute(OutboxEvent.__table__.delete())
        await session.execute(ProcessedEvent.__table__.delete())
        # Clean up test catalog_items (cross-service, created by advanced filter tests)
        await session.execute(text("DELETE FROM catalog_item"))
        await session.commit()


@pytest_asyncio.fixture()
async def sample_library(db_session: AsyncSession) -> UserLibrary:
    """Create sample library for tests."""
    import uuid

    from sqlalchemy import text

    # Create a tenant first (required by FK)
    tenant_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO tenant (id, code, name, is_active)
        VALUES (:tid, :code, :name, true)
    """), {"tid": str(tenant_id), "code": f"test-{tenant_id.hex[:8]}", "name": "Test Tenant"})

    library = UserLibrary(
        tenant_id=tenant_id,  # UUID type now
        user_id="test-user",
        name="Test Collection",
    )
    db_session.add(library)
    await db_session.flush()
    return library


@pytest_asyncio.fixture()
async def sample_tenant(db_session: AsyncSession) -> uuid.UUID:
    """Create a sample tenant for tests.

    Returns the tenant UUID.
    """
    from sqlalchemy import text

    tenant_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO tenant (id, code, name, is_active)
        VALUES (:tid, :code, :name, true)
        ON CONFLICT (id) DO NOTHING
    """), {"tid": str(tenant_id), "code": f"test-{tenant_id.hex[:8]}", "name": "Test Tenant"})

    return tenant_id


@pytest_asyncio.fixture()
async def http_client(
    db_session: AsyncSession,
    ensure_test_tenant: uuid.UUID,
) -> AsyncGenerator[AsyncClient, None]:
    """Create HTTP test client with DB session override and default headers."""
    from library_service.api.dependencies import get_db_session

    # Override the DB session dependency for tests
    async def override_get_db_session():
        yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session

    # Default headers for all requests
    default_headers = {
        "X-Tenant-ID": str(ensure_test_tenant),
        "X-User-ID": "test-user",
    }

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers=default_headers,
        ) as client:
            yield client
    finally:
        # Clean up override
        app.dependency_overrides.clear()


@pytest_asyncio.fixture()
async def http_client_with_headers(
    http_client: AsyncClient,
    ensure_test_tenant: uuid.UUID,
) -> AsyncClient:
    """HTTP client with proper tenant/user headers pre-configured.

    Use this fixture for tests that need valid headers but don't need
    to customize them per-request.
    """
    # Create a new client with headers
    transport = ASGITransport(app=app)
    return AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={
            "X-Tenant-ID": str(ensure_test_tenant),
            "X-User-ID": "test-user",
        },
    )


@pytest_asyncio.fixture()
async def test_game(db_session: AsyncSession):
    """Get or create the 'mtg' game for tests.

    Uses the seed data game if it exists (from migrations),
    otherwise creates one.
    """
    from sqlalchemy import text

    result = await db_session.execute(
        text("SELECT id FROM game WHERE code = 'mtg'")
    )
    row = result.first()
    if row:
        return row[0]  # Return existing game UUID

    # Create if not exists
    game_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO game (id, code, name, is_active, created_at, updated_at)
        VALUES (:gid, :code, :name, true, NOW(), NOW())
        ON CONFLICT (code) DO NOTHING
    """), {"gid": str(game_id), "code": "mtg", "name": "Magic: The Gathering"})
    return game_id


@pytest.fixture
def mock_nats() -> Mock:
    """Create mock NATS client."""
    mock = Mock()
    mock.js = Mock()
    mock.jetstream = Mock(return_value=mock.js)
    mock.is_connected = True
    return mock


@pytest.fixture
def sample_catalog_resolved_event(ensure_test_tenant: uuid.UUID) -> dict[str, Any]:
    """Sample catalog resolved event data.

    Args:
        ensure_test_tenant: The test tenant ID from the fixture

    Returns:
        Dictionary with event data
    """
    import uuid

    test_tenant_id = str(ensure_test_tenant)

    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "evt.catalog.resolved.v1",
        "schema_version": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": "catalog-service",
        "tenant_id": test_tenant_id,
        "user_id": "test-user",
        "correlation_id": str(uuid.uuid4()),
        "idempotency_key": str(uuid.uuid4()),
        "payload": {
            "batch_id": str(uuid.uuid4()),
            "item_index": 0,
            "raw_text": "Lightning Bolt",
            "quantity": 4,
            "card": {
                "catalog_card_id": "scryfall-abc123",
                "name": "Lightning Bolt",
                "set_code": "A25",
                "set_name": "Masters 25",
                "collector_number": "141",
                "tcg": "mtg",
                "rarity": "uncommon",
                "image_uri": "https://images.scryfall.com/lightning-bolt.jpg",
            },
            "resolved_at": datetime.now(UTC).isoformat(),
        },
    }


@pytest.fixture
def mock_settings(test_settings: Settings) -> Mock:
    """Mock settings for tests."""
    mock = Mock(spec=Settings)
    mock.database_url = test_settings.database_url
    mock.nats_url = test_settings.nats_url
    mock.nats_client_id = test_settings.nats_client_id
    mock.api_host = test_settings.api_host
    mock.api_port = test_settings.api_port
    mock.log_level = test_settings.log_level
    mock.outbox_relay_interval_seconds = 0.1  # Faster for tests
    mock.outbox_relay_batch_size = 10
    mock.consumer_fetch_size = 5
    mock.consumer_timeout_ms = 100
    mock.default_tenant_id = test_settings.default_tenant_id
    return mock


# Patch settings globally
@pytest.fixture(autouse=True)
def patch_settings(mock_settings: Mock):
    """Patch settings for all tests."""
    with patch("library_service.config.get_settings", return_value=mock_settings):
        yield


# Clean up rate limiter and metrics state between tests
@pytest.fixture(autouse=True)
def cleanup_singletons():
    """Clean up singleton state between tests."""
    yield
    # Cleanup after each test
    try:
        from library_service.api.rate_limit import RateLimiter
        limiter = RateLimiter.get_instance()
        if limiter:
            limiter._states.clear()
    except Exception:
        pass

    try:
        from library_service.api.metrics import MetricsRegistry
        registry = MetricsRegistry.get_instance()
        if registry:
            registry.reset_metrics()
    except Exception:
        pass


@pytest_asyncio.fixture(autouse=True)
async def ensure_test_tenant(db_session: AsyncSession) -> uuid.UUID:
    """Ensure a test tenant exists in the database.

    This fixture runs before every test to ensure there's at least one tenant
    available for tests that need a tenant_id.

    Note: Uses a deterministic UUID for test reliability. The tenant is created
    once per test session and reused across tests, which is safe because all
    tests properly clean up their data (via the db_session fixture).

    Returns:
        The test tenant UUID
    """
    from sqlalchemy import text

    # Use namespace UUID for deterministic but unique test tenant
    # Using DNS namespace + "test-library-tenant" for reproducibility
    tenant_id = uuid.uuid5(uuid.NAMESPACE_DNS, "test-library-tenant.mtcg.local")

    # Check if tenant exists, create if not
    result = await db_session.execute(
        text("SELECT id FROM tenant WHERE id = :tid"),
        {"tid": str(tenant_id)}
    )
    if result.first() is None:
        await db_session.execute(text("""
            INSERT INTO tenant (id, code, name, is_active)
            VALUES (:tid, :code, :name, true)
            ON CONFLICT (id) DO NOTHING
        """), {"tid": str(tenant_id), "code": "test-tenant", "name": "Test Tenant"})
        await db_session.commit()

    return tenant_id
