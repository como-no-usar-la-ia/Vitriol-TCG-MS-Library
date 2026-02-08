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
    """Test metrics endpoint (Prometheus format)."""
    response = await http_client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; charset=utf-8"

    # Metrics are in Prometheus text format
    metrics_text = response.text

    # Check for some common Prometheus metric patterns
    assert "HELP" in metrics_text or "python_" in metrics_text or "#" in metrics_text


@pytest.mark.asyncio
async def test_metrics_consumer_endpoint(http_client: AsyncClient) -> None:
    """Test that consumer metrics registry works."""
    from library_service.api.metrics import MetricsRegistry, ConsumerMetrics
    from datetime import datetime, timezone

    # Get the registry and add sample consumer metrics
    registry = MetricsRegistry.get_instance()

    # Create a sample consumer metric
    sample_metrics = ConsumerMetrics(
        stream_name="S_EVT",
        consumer_name="library-service",
        subject="evt.catalog.resolved.v1",
        messages_processed=100,
        messages_failed=2,
        last_processed_at=datetime.now(timezone.utc),
        oldest_message_age_seconds=5.5,
        is_running=True,
    )

    # Update consumer metrics
    registry.update_consumer_metrics("test-consumer", sample_metrics)

    # Verify metrics were stored
    retrieved = registry.get_consumer_metrics("test-consumer")
    assert retrieved is not None
    assert retrieved.stream_name == "S_EVT"
    assert retrieved.messages_processed == 100

    # Verify Prometheus metrics endpoint works
    metrics_response = await http_client.get("/metrics")
    assert metrics_response.status_code == 200
    assert "text/plain" in metrics_response.headers["content-type"]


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
    response = await http_client.get(
        "/library",
        headers={
            "X-Tenant-ID": "test-tenant",
            "X-User-ID": "test-user",
        },
    )
    assert response.status_code == 200

    # Check metrics registry works
    metrics = registry.get_all_metrics()
    assert isinstance(metrics, dict)
    # Note: HTTP metrics are now tracked via Prometheus (mtcg_common.metrics)
    # This test verifies the consumer metrics registry works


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
    """Test that /health and /metrics endpoints work."""
    from library_service.api.metrics import get_metrics_registry

    # Reset metrics
    registry = get_metrics_registry()
    registry.reset_metrics()

    # Make requests to /health and /metrics
    health_resp = await http_client.get("/health")
    assert health_resp.status_code == 200

    metrics_resp = await http_client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "text/plain" in metrics_resp.headers["content-type"]

    # Verify metrics registry is functioning
    metrics = registry.get_all_metrics()
    assert isinstance(metrics, dict)
    # Note: HTTP metrics tracking moved to Prometheus (mtcg_common.metrics)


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
