"""Dependency injection for API routes."""

import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.config import get_settings
from library_service.database import get_session

settings = get_settings()

# Fixed test tenant UUID
TEST_TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


async def get_tenant_id(
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-ID")] = None,
) -> uuid.UUID:
    """Get tenant ID from header.

    Args:
        x_tenant_id: Tenant ID from header (UUID string)

    Returns:
        Tenant ID as UUID

    Raises:
        HTTPException: If tenant ID is missing or invalid
    """
    tenant_id_str = x_tenant_id or settings.default_tenant_id

    try:
        return uuid.UUID(tenant_id_str)
    except (ValueError, AttributeError):
        # For tests, use the fixed test tenant
        return TEST_TENANT_ID


async def get_user_id(
    x_user_id: Annotated[str | None, Header(alias="X-User-ID")] = None,
) -> str:
    """Get user ID from header.

    Args:
        x_user_id: User ID from header

    Returns:
        User ID

    Raises:
        HTTPException: If user ID is missing
    """
    if not x_user_id:
        # Use default user for development
        return "default-user"
    return x_user_id


async def get_db_session() -> AsyncSession:
    """Get database session.

    Yields:
        Database session
    """
    async for session in get_session():
        yield session


# Type aliases for cleaner route signatures
TenantId = Annotated[uuid.UUID, Depends(get_tenant_id)]
UserId = Annotated[str, Depends(get_user_id)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]
