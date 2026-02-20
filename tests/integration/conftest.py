"""Pytest fixtures for Library Service integration tests.

These fixtures use a real PostgreSQL database for integration testing.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from library_service.db.models import Base


# Integration test database URL
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://__REDACTADO_URL_CON_CREDENCIAL_DE_MICROSERVICES_SEAR__@localhost:5432/mtcg"
)


@pytest.fixture(scope="session")
def event_loop() -> asyncio.AbstractEventLoop:
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(autouse=True)
async def cleanup_global_engine():
    """Cleanup global engine and session factory between tests.

    This is needed because the consumer uses get_session_factory() which
    creates a global engine that can have connections tied to previous
    event loops.
    """
    yield
    # After each test, dispose the global engine
    from library_service import database
    await database.close_db()


@pytest_asyncio.fixture(scope="session")
async def integration_engine():
    """Create database engine for integration tests."""
    # Use postgresql+asyncpg driver and pool to avoid psycopg2 conflict
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.dialects.postgresql import asyncpg

    # Use postgresql+asyncpg in TEST_DATABASE_URL
    db_url = TEST_DATABASE_URL.replace(
        "postgresql+asyncpg://",
        "postgresql+asyncpg://"
    )

    # Use NullPool to avoid connection issues between tests
    from sqlalchemy.pool import NullPool
    engine = create_async_engine(
        db_url,
        echo=False,
        poolclass=NullPool,
    )

    # Ensure all tables exist
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


@pytest_asyncio.fixture()
async def integration_db_session(
    integration_engine,
) -> AsyncGenerator[AsyncSession, None]:
    """Create database session for integration tests.

    Tests should use unique identifiers (tenant_id, user_id) for isolation.
    """
    async_session = async_sessionmaker(
        integration_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_session() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture()
async def integration_tenant_id(
    integration_db_session: AsyncSession,
) -> uuid.UUID:
    """Tenant ID for integration tests - creates the tenant if needed."""
    # Use a fixed UUID for consistency
    tenant_id = uuid.UUID("692d4aea-ccbd-4228-90f9-00b258e6e1af")

    # Ensure tenant exists
    result = await integration_db_session.execute(
        text("SELECT id FROM tenant WHERE id = :tid"),
        {"tid": str(tenant_id)}
    )
    if result.first() is None:
        await integration_db_session.execute(text("""
            INSERT INTO tenant (id, code, name, is_active)
            VALUES (:tid, :code, :name, true)
            ON CONFLICT (id) DO NOTHING
        """), {"tid": str(tenant_id), "code": "library-integration-test", "name": "Library Integration Test Tenant"})
        await integration_db_session.commit()

    return tenant_id


@pytest.fixture
def integration_user_id() -> str:
    """Unique user ID for integration test isolation."""
    return f"lib-user-{uuid.uuid4()}"


@pytest.fixture
def integration_library_id() -> uuid.UUID:
    """Unique library ID for integration tests."""
    return uuid.uuid4()


@pytest.fixture
def sample_catalog_resolved_event_data(
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
) -> dict:
    """Sample catalog resolved event data for integration tests."""
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "evt.catalog.resolved.v1",
        "schema_version": 1,
        "occurred_at": "2024-01-29T12:00:00Z",
        "producer": "catalog-service",
        "tenant_id": str(integration_tenant_id),  # Convert UUID to string for event
        "user_id": integration_user_id,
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
            "resolved_at": "2024-01-29T12:00:00Z",
        },
    }


@pytest_asyncio.fixture()
async def integration_cleanup_library_data(
    integration_db_session: AsyncSession,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
):
    """Cleanup library data created during integration test."""
    yield

    # Note: Only clean unified tables by service_name
    # tenant_id is UUID for user_library but varchar for outbox_event_unified

    # Delete in correct order (respecting FKs)
    await integration_db_session.execute(
        text("DELETE FROM library_item_audit WHERE library_id IN (SELECT id FROM user_library WHERE tenant_id = :t AND user_id = :u)"),
        {"t": str(integration_tenant_id), "u": integration_user_id},
    )
    await integration_db_session.execute(
        text("DELETE FROM library_item WHERE library_id IN (SELECT id FROM user_library WHERE tenant_id = :t AND user_id = :u)"),
        {"t": str(integration_tenant_id), "u": integration_user_id},
    )
    await integration_db_session.execute(
        text("DELETE FROM library_location WHERE library_id IN (SELECT id FROM user_library WHERE tenant_id = :t AND user_id = :u)"),
        {"t": str(integration_tenant_id), "u": integration_user_id},
    )
    await integration_db_session.execute(
        text("DELETE FROM user_library WHERE tenant_id = :t AND user_id = :u"),
        {"t": str(integration_tenant_id), "u": integration_user_id},
    )
    # Clean unified tables by service_name
    await integration_db_session.execute(
        text("DELETE FROM outbox_poison_unified WHERE service_name = 'library'"),
    )
    await integration_db_session.execute(
        text("DELETE FROM processed_event_unified WHERE service_name = 'library'"),
    )
    await integration_db_session.execute(
        text("DELETE FROM outbox_event_unified WHERE service_name = 'library'"),
    )
    # Clean test catalog items
    # Tests create items with set_code starting with "TEST-"
    await integration_db_session.execute(
        text("DELETE FROM catalog_item WHERE set_code LIKE 'TEST-%'"),
    )
    await integration_db_session.commit()
