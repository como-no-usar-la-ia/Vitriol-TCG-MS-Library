"""Dependency injection for API routes."""

import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from library_service.config import get_settings
from library_service.database import get_session

settings = get_settings()


async def get_tenant_id(
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-ID")] = None,
) -> str:
    """Get tenant ID from header.

    Args:
        x_tenant_id: Tenant ID from header

    Returns:
        Tenant ID

    Raises:
        HTTPException: If tenant ID is missing
    """
    if not x_tenant_id:
        # Use default tenant for development
        return settings.default_tenant_id
    return x_tenant_id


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
TenantId = Annotated[str, Depends(get_tenant_id)]
UserId = Annotated[str, Depends(get_user_id)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]
