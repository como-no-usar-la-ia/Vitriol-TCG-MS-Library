"""CLI entry point for Library Service."""

import asyncio
import logging
import signal
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import click
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from library_service.api.metrics import MetricsMiddleware, get_metrics_registry
from library_service.api.rate_limit import RateLimitMiddleware
from library_service.api.routes import router
from library_service.config import get_settings
from library_service.database import close_db, get_session_factory, wait_for_db
from library_service.nats import (
    CatalogResolvedConsumer,
    DLQConsumer,
    NatsServiceManager,
    OutboxRelay,
)

settings = get_settings()

# Configure logging
logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def setup_logging() -> None:
    """Setup structured logging based on settings."""
    if settings.log_format == "json":
        import json_logging

        json_logging.init_serializer()
        json_logging.init_request_instrument(
            app,
            exclude_urls=["/health", "/metrics"],
        )


# Lifespan management
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan."""
    # Startup
    logger.info("Starting Library Service...")
    await wait_for_db()
    logger.info("Database ready")

    # Initialize metrics
    get_metrics_registry()

    yield

    # Shutdown
    logger.info("Shutting down Library Service...")
    await close_db()
    logger.info("Database connections closed")


# FastAPI app
app = FastAPI(
    title="Library Service",
    description="User inventory management for Multi-TCG",
    version="0.1.0",
    lifespan=lifespan,
)

# Metrics middleware (must be first to track all requests)
app.add_middleware(MetricsMiddleware)

# Rate limiting middleware
app.add_middleware(
    RateLimitMiddleware,
    default_limit=settings.rate_limit_per_tenant if hasattr(settings, "rate_limit_per_tenant") else 60,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routes
app.include_router(router)


@app.get("/health")
async def health_check():
    """Health check endpoint with detailed status."""
    return {
        "status": "healthy",
        "service": "library-service",
        "version": "0.1.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/metrics")
async def metrics():
    """Metrics endpoint for observability."""
    registry = get_metrics_registry()
    return registry.get_all_metrics()


# CLI
@click.group()
def cli() -> None:
    """Library Service CLI."""
    pass


@cli.command()
@click.option("--host", default="0.0.0.0", help="Host to bind to")
@click.option("--port", default=8002, help="Port to bind to")
def serve(host: str, port: int) -> None:
    """Start the HTTP API server."""

    def signal_handler(sig, frame):
        logger.info("Received shutdown signal")
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    uvicorn.run(
        "library_service.main:app",
        host=host or settings.api_host,
        port=port or settings.api_port,
        workers=settings.api_workers,
        log_level=settings.log_level.lower(),
    )


@cli.command()
@click.option("--max-reconnect", default=None, type=int, help="Max reconnection attempts")
def consumer(max_reconnect: int | None) -> None:
    """Start NATS consumer for catalog resolved events."""

    async def run_consumer() -> None:
        """Run consumer with shutdown handling."""
        manager = NatsServiceManager(max_reconnect_attempts=max_reconnect)

        async def signal_handler():
            logger.info("Received shutdown signal, stopping consumer...")
            await manager.close()

        loop = asyncio.get_event_loop()
        loop.add_signal_handler(signal.SIGINT, lambda: asyncio.create_task(signal_handler()))
        loop.add_signal_handler(signal.SIGTERM, lambda: asyncio.create_task(signal_handler()))

        try:
            async with manager:
                js = manager.get_service().jetstream
                consumer = CatalogResolvedConsumer(js)
                await consumer.start()
        except Exception as e:
            logger.error(f"Consumer error: {e}")
            sys.exit(1)

    asyncio.run(run_consumer())


@cli.command()
@click.option("--max-reconnect", default=None, type=int, help="Max reconnection attempts")
def outbox_relay(max_reconnect: int | None) -> None:
    """Start outbox relay to publish pending events."""

    async def run_relay() -> None:
        """Run relay with shutdown handling."""
        manager = NatsServiceManager(max_reconnect_attempts=max_reconnect)

        async def signal_handler():
            logger.info("Received shutdown signal, stopping relay...")
            await manager.close()

        loop = asyncio.get_event_loop()
        loop.add_signal_handler(signal.SIGINT, lambda: asyncio.create_task(signal_handler()))
        loop.add_signal_handler(signal.SIGTERM, lambda: asyncio.create_task(signal_handler()))

        try:
            async with manager:
                js = await manager.get_service()
                relay = OutboxRelay(js, lambda: get_session_factory)
                await relay.start()
        except Exception as e:
            logger.error(f"Relay error: {e}")
            sys.exit(1)

    asyncio.run(run_relay())


@cli.command()
@click.option("--max-reconnect", default=None, type=int, help="Max reconnection attempts")
def dlq_consumer(max_reconnect: int | None) -> None:
    """Start DLQ consumer for monitoring failed events."""

    async def run_dlq() -> None:
        """Run DLQ consumer with shutdown handling."""
        manager = NatsServiceManager(max_reconnect_attempts=max_reconnect)

        async def signal_handler():
            logger.info("Received shutdown signal, stopping DLQ consumer...")
            await manager.close()

        loop = asyncio.get_event_loop()
        loop.add_signal_handler(signal.SIGINT, lambda: asyncio.create_task(signal_handler()))
        loop.add_signal_handler(signal.SIGTERM, lambda: asyncio.create_task(signal_handler()))

        try:
            async with manager:
                js = await manager.get_service()
                dlq = DLQConsumer(js, lambda: get_session_factory)
                await dlq.start()
        except Exception as e:
            logger.error(f"DLQ consumer error: {e}")
            sys.exit(1)

    asyncio.run(run_dlq())


if __name__ == "__main__":
    cli()
