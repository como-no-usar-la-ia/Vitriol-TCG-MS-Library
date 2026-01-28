"""Pytest configuration and fixtures for Library Service tests."""

import asyncio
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

# Test database URL
TEST_DATABASE_URL = "postgresql+asyncpg://__REDACTADO_URL_CON_CREDENCIAL_DE_MICROSERVICES_SEAR__@localhost:5432/mtcg_test"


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
        nats_url="__REDACTADO_NATS_USER_PASS__//localhost:4222",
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
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    # Drop tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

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
        await session.rollback()


@pytest_asyncio.fixture()
async def sample_library(db_session: AsyncSession) -> UserLibrary:
    """Create sample library for tests."""
    library = UserLibrary(
        tenant_id="test-tenant",
        user_id="test-user",
        name="Test Collection",
    )
    db_session.add(library)
    await db_session.flush()
    return library


@pytest_asyncio.fixture()
async def http_client() -> AsyncGenerator[AsyncClient, None]:
    """Create HTTP test client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        yield client


@pytest.fixture
def mock_nats() -> Mock:
    """Create mock NATS client."""
    mock = Mock()
    mock.js = Mock()
    mock.jetstream = Mock(return_value=mock.js)
    mock.is_connected = True
    return mock


@pytest.fixture
def sample_catalog_resolved_event() -> dict[str, Any]:
    """Sample catalog resolved event data."""
    import uuid

    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "evt.catalog.resolved.v1",
        "schema_version": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": "catalog-service",
        "tenant_id": "test-tenant",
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
