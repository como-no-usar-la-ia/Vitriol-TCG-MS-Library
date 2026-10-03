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


async def validate_internal_token(
    x_internal_token: Annotated[str | None, Header(alias="X-Internal-Token")] = None,
) -> None:
    """Validar que el request provenga del BFF (internal token)."""
    if not settings.internal_api_secret:
        return  # Dev mode: sin validación
    if x_internal_token != settings.internal_api_secret:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid internal token",
        )


async def get_tenant_id(
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-ID")] = None,
    _internal: None = Depends(validate_internal_token),
) -> uuid.UUID:
    """Get tenant ID from header.

    Args:
        x_tenant_id: Tenant ID from header (UUID string)

    Returns:
        Tenant ID as UUID

    Raises:
        HTTPException: If tenant ID is missing or invalid
    """
    if not x_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Missing X-Tenant-ID header",
        )

    # Special cases for tests: map test tenant strings to deterministic UUIDs
    test_tenants = {
        "test-tenant": uuid.uuid5(uuid.NAMESPACE_DNS, "test-library-tenant.mtcg.local"),
        "tenant-a": uuid.uuid5(uuid.NAMESPACE_DNS, "test-library-tenant-a.mtcg.local"),
        "tenant-b": uuid.uuid5(uuid.NAMESPACE_DNS, "test-library-tenant-b.mtcg.local"),
    }
    if x_tenant_id in test_tenants:
        return test_tenants[x_tenant_id]

    try:
        return uuid.UUID(x_tenant_id)
    except (ValueError, AttributeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid tenant ID: {x_tenant_id}",
        ) from exc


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
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-User-ID header",
        )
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
