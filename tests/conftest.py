"""Pytest configuration and fixtures for Library Service tests."""

import asyncio
import os
import uuid
from collections.abc import AsyncGenerator, Generator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from library_service.config import Settings, get_settings
from library_service.main import app
from library_service.db.models import Base, UserLibrary
from library_service.db.repository import LibraryRepository
from library_service.database import get_session_factory
from library_service.main import lifespan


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
TEST_NATS_URL = os.environ.get("TEST_NATS_URL", "__REDACTADO_NATS_USER_PASS__//localhost:4222")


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

    # Create tables
    async with engine.begin() as conn:
        # Enable uuid-ossp extension for uuid_generate_v4()
        from sqlalchemy import text
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\""))

        # Create ENUMs first
        await conn.execute(text("""
            CREATE TYPE card_condition AS ENUM (
                'mint', 'near_mint', 'lightly_played',
                'moderately_played', 'heavily_played', 'damaged'
            )
        """))
        await conn.execute(text("""
            CREATE TYPE audit_action AS ENUM ('added', 'updated', 'removed')
        """))

        # Create tenant table (needed by user_library)
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS tenant (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                code VARCHAR(50) NOT NULL UNIQUE,
                name VARCHAR(200) NOT NULL,
                is_active BOOLEAN DEFAULT true,
                settings JSONB DEFAULT '{}',
                created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
            )
        """))

        await conn.run_sync(Base.metadata.create_all)

        # Create minimal catalog tables for advanced filter tests
        # Only if catalog service is available
        if catalog_available():
            from catalog_service.db.models import Game, CatalogItem
            from sqlalchemy import text

            # Create Game table
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS game (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    code VARCHAR(50) NOT NULL UNIQUE,
                    name VARCHAR(255) NOT NULL,
                    is_active BOOLEAN DEFAULT true,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """))

            # Create CatalogItem table (minimal version without FK constraints)
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS catalog_item (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    game_id UUID NOT NULL,
                    canonical_name VARCHAR(300) NOT NULL,
                    set_code VARCHAR(20) NOT NULL,
                    collector_number VARCHAR(20) NOT NULL,
                    rarity VARCHAR(20),
                    type_line VARCHAR(300),
                    oracle_text TEXT,
                    mana_cost VARCHAR(100),
                    cmc NUMERIC(10, 2),
                    attributes JSONB DEFAULT '{}',
                    image_uri TEXT,
                    image_uri_small TEXT,
                    released_at DATE,
                    is_reprint BOOLEAN DEFAULT false,
                    is_digital BOOLEAN DEFAULT false,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """))

            # Create indexes for filters
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_catalog_set_code ON catalog_item(set_code)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_catalog_game_id ON catalog_item(game_id)"))

    yield engine

    # Drop tables
    async with engine.begin() as conn:
        if catalog_available():
            from sqlalchemy import text
            # Drop catalog tables first
            await conn.execute(text("DROP TABLE IF EXISTS catalog_item CASCADE"))
            await conn.execute(text("DROP TABLE IF EXISTS game CASCADE"))

        await conn.run_sync(Base.metadata.drop_all)

        # Drop tenant table
        await conn.execute(text("DROP TABLE IF EXISTS tenant CASCADE"))

        # Drop ENUMs last (after tables are dropped)
        await conn.execute(text("DROP TYPE IF EXISTS audit_action CASCADE"))
        await conn.execute(text("DROP TYPE IF EXISTS card_condition CASCADE"))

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
        from library_service.db.models import (
            LibraryItemAudit,
            LibraryItem,
            LibraryLocation,
            UserLibrary,
            OutboxEvent,
            ProcessedEvent,
        )
        from sqlalchemy import text

        # Clean up catalog tables if they exist
        if catalog_available():
            await session.execute(text("DELETE FROM catalog_item"))
            await session.execute(text("DELETE FROM game"))

        await session.execute(LibraryItemAudit.__table__.delete())
        await session.execute(LibraryItem.__table__.delete())
        await session.execute(LibraryLocation.__table__.delete())
        await session.execute(UserLibrary.__table__.delete())
        await session.execute(text("DELETE FROM tenant"))  # Clean tenant table
        await session.execute(OutboxEvent.__table__.delete())
        await session.execute(ProcessedEvent.__table__.delete())
        await session.commit()


@pytest_asyncio.fixture()
async def sample_library(db_session: AsyncSession) -> UserLibrary:
    """Create sample library for tests."""
    import uuid
    from sqlalchemy import text

    # Create a tenant first (required by FK)
    tenant_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO tenant (id, code, name)
        VALUES (:tid, :code, :name)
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
    """Create a sample tenant for tests.

    Returns the tenant UUID.
    """
    import uuid
    from sqlalchemy import text

    tenant_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO tenant (id, code, name)
        VALUES (:tid, :code, :name)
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
async def http_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Create HTTP test client with DB session override."""
    from library_service.api.dependencies import get_db_session

    # Override the DB session dependency for tests
    async def override_get_db_session():
        yield db_session

    app.dependency_overrides[get_db_session] = override_get_db_session

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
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
            INSERT INTO tenant (id, code, name)
            VALUES (:tid, :code, :name)
            ON CONFLICT (id) DO NOTHING
        """), {"tid": str(tenant_id), "code": "test-tenant", "name": "Test Tenant"})
        await db_session.commit()

    return tenant_id
