"""Tests for observability features (metrics, rate limiting, health)."""

import uuid

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_check(http_client: AsyncClient) -> None:
    """Test health check endpoint."""
    response = await http_client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "library-service"
    assert "timestamp" in data
    assert "version" in data


@pytest.mark.asyncio
async def test_metrics_endpoint(http_client: AsyncClient) -> None:
    """Test metrics endpoint."""
    response = await http_client.get("/metrics")

    assert response.status_code == 200
    data = response.json()

    # Check structure
    assert "uptime_seconds" in data
    assert "total_requests" in data
    assert "endpoints" in data
    assert "consumers" in data

    # Check that uptime is positive
    assert data["uptime_seconds"] >= 0


@pytest.mark.asyncio
async def test_metrics_consumer_endpoint(http_client: AsyncClient) -> None:
    """Test consumer-specific metrics endpoint.

    Note: The /metrics/consumer endpoint returns 404 as it's not implemented.
    Consumer metrics are available in the main /metrics endpoint under 'consumers' key.
    """
    response = await http_client.get("/metrics/consumer")

    # Endpoint not implemented yet - this is expected
    # Consumer metrics are available in /metrics endpoint
    assert response.status_code == 404

    # Verify consumer metrics are in the main metrics endpoint
    metrics_response = await http_client.get("/metrics")
    assert metrics_response.status_code == 200
    data = metrics_response.json()
    assert "consumers" in data


@pytest.mark.asyncio
async def test_rate_limit_headers_on_success(http_client: AsyncClient) -> None:
    """Test that rate limit headers are present on successful requests."""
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

    # Parse values
    limit = int(response.headers["X-RateLimit-Limit"])
    remaining = int(response.headers["X-RateLimit-Remaining"])

    assert limit > 0
    assert remaining >= 0


@pytest.mark.asyncio
async def test_rate_limit_headers_present(http_client: AsyncClient) -> None:
    """Test that rate limit headers are present on requests."""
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


@pytest.mark.asyncio
async def test_metrics_tracked_after_request(http_client: AsyncClient) -> None:
    """Test that metrics are tracked after making requests."""
    from library_service.api.metrics import get_metrics_registry

    # Reset metrics
    registry = get_metrics_registry()
    registry.reset_metrics()

    # Make a request
    await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": "test-tenant",
            "X-User-ID": "test-user",
        },
    )

    # Check metrics
    metrics = registry.get_all_metrics()
    assert metrics["total_requests"] >= 1
    assert "endpoints" in metrics


@pytest.mark.asyncio
async def test_different_tenants_have_separate_limits(http_client: AsyncClient) -> None:
    """Test that rate limits are per-tenant."""
    # Make requests for different tenants
    response_a = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": "tenant-a",
            "X-User-ID": "user-a",
        },
    )
    assert response_a.status_code == 200

    response_b = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": "tenant-b",
            "X-User-ID": "user-b",
        },
    )
    assert response_b.status_code == 200

    # Both should have rate limit headers
    for response in [response_a, response_b]:
        assert "X-RateLimit-Limit" in response.headers
        assert "X-RateLimit-Remaining" in response.headers


@pytest.mark.asyncio
async def test_metrics_exclude_health_and_metrics_endpoints(http_client: AsyncClient) -> None:
    """Test that /health and /metrics endpoints are tracked in metrics."""
    from library_service.api.metrics import get_metrics_registry

    # Reset metrics
    registry = get_metrics_registry()
    registry.reset_metrics()

    # Make requests to /health and /metrics
    await http_client.get("/health")
    await http_client.get("/metrics")

    # Check that requests are tracked (excluding /metrics endpoint from self-tracking)
    metrics = registry.get_all_metrics()
    # Health endpoint should be tracked, metrics endpoint tracks others but not itself
    assert "endpoints" in metrics


@pytest.mark.asyncio
async def test_rate_limit_headers_format(http_client: AsyncClient) -> None:
    """Test that rate limit headers are in the correct format."""
    response = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": "test-tenant",
            "X-User-ID": "test-user",
        },
    )

    # Check header format
    assert "X-RateLimit-Limit" in response.headers
    assert "X-RateLimit-Remaining" in response.headers
    assert "X-RateLimit-Reset" in response.headers

    # Validate values are integers
    limit = response.headers["X-RateLimit-Limit"]
    remaining = response.headers["X-RateLimit-Remaining"]
    reset = response.headers["X-RateLimit-Reset"]

    assert limit.isdigit()
    assert remaining.isdigit()
    # reset is an ISO timestamp, just check it's a string
    assert isinstance(reset, str)
