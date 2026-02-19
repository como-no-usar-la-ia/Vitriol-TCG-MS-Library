"""CLI entry point for Library Service."""

import asyncio
import signal
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import click
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from library_service.api.metrics import PrometheusASGIMiddleware, metrics_endpoint
from library_service.api.rate_limit import RateLimitMiddleware
from library_service.api.routes import router
from library_service.api.deck_routes import router as deck_router
from library_service.config import get_settings
from library_service.database import close_db, get_session_factory, wait_for_db
from library_service.nats import (
    CatalogResolvedConsumer,
    DLQConsumer,
    NatsServiceManager,
    OutboxRelay,
)

settings = get_settings()


# Lifespan management
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan."""
    # Startup
    from mtcg_common.logging import get_logger

    logger = get_logger(__name__)
    logger.info("Starting Library Service...")
    await wait_for_db()
    logger.info("Database ready")

    # Setup database metrics
    from library_service.database import get_engine
    from mtcg_common.db_metrics import setup_db_metrics

    engine = get_engine()
    setup_db_metrics(engine, db_name="library")
    logger.info("Database metrics initialized")

    # Initialize metrics info
    from mtcg_common.metrics import init_metrics

    init_metrics(
        service_name="library-service",
        service_version="0.1.0",
        environment=settings.environment if hasattr(settings, "environment") else "development",
    )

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

# Prometheus metrics middleware (must be first to track all requests)
app.add_middleware(PrometheusASGIMiddleware, app_name="library-service")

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
app.include_router(deck_router)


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
    return await metrics_endpoint()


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

    from mtcg_common.logging import configure_logging, get_logger

    # Configure structured logging
    configure_logging(
        service_name="library-service",
        environment=settings.environment if hasattr(settings, "environment") else "development",
        log_level=settings.log_level,
        json_format=settings.log_format == "json" if hasattr(settings, "log_format") else True,
    )

    logger = get_logger(__name__)

    def signal_handler(sig, frame):
        logger.info("Received shutdown signal")
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    logger.info(
        "Starting Library Service",
        host=host or settings.api_host,
        port=port or settings.api_port,
        workers=settings.api_workers,
    )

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

    from mtcg_common.logging import configure_logging, get_logger

    configure_logging(
        service_name="library-service",
        environment=settings.environment if hasattr(settings, "environment") else "development",
        log_level=settings.log_level,
        json_format=settings.log_format == "json" if hasattr(settings, "log_format") else True,
    )

    logger = get_logger(__name__)

    async def run_consumer() -> None:
        """Run consumer with shutdown handling."""
        from library_service.nats.client import get_nats_service, close_nats_service
        from library_service.nats.consumer import CatalogResolvedConsumer

        # Initialize NATS
        nats_service = await get_nats_service()

        # Create and start consumer
        consumer_instance = CatalogResolvedConsumer(
            js=nats_service.jetstream,
        )

        def signal_handler(sig, frame):
            logger.info("Received shutdown signal")
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        try:
            await consumer_instance.start()
        except KeyboardInterrupt:
            logger.info("Received interrupt, shutting down...")
            await consumer_instance.stop()
            await close_nats_service()

    asyncio.run(run_consumer())


@cli.command()
@click.option("--max-reconnect", default=None, type=int, help="Max reconnection attempts")
def outbox_relay(max_reconnect: int | None) -> None:
    """Start outbox relay to publish pending events."""

    from mtcg_common.logging import configure_logging, get_logger

    configure_logging(
        service_name="library-service",
        environment=settings.environment if hasattr(settings, "environment") else "development",
        log_level=settings.log_level,
        json_format=settings.log_format == "json" if hasattr(settings, "log_format") else True,
    )

    logger = get_logger(__name__)

    async def run_relay() -> None:
        """Run relay with shutdown handling."""
        from library_service.nats.client import get_nats_service, close_nats_service
        from library_service.nats.publisher import OutboxRelay

        # Initialize NATS
        nats_service = await get_nats_service()

        # Create and start relay
        relay = OutboxRelay(
            js=nats_service.jetstream,
            session_factory=get_session_factory,
        )

        def signal_handler(sig, frame):
            logger.info("Received shutdown signal")
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        try:
            await relay.start()
        except KeyboardInterrupt:
            logger.info("Received interrupt, shutting down...")
            await relay.stop()
            await close_nats_service()

    asyncio.run(run_relay())


@cli.command()
@click.option("--max-reconnect", default=None, type=int, help="Max reconnection attempts")
def dlq_consumer(max_reconnect: int | None) -> None:
    """Start DLQ consumer for monitoring failed events."""

    from mtcg_common.logging import configure_logging, get_logger

    configure_logging(
        service_name="library-service",
        environment=settings.environment if hasattr(settings, "environment") else "development",
        log_level=settings.log_level,
        json_format=settings.log_format == "json" if hasattr(settings, "log_format") else True,
    )

    logger = get_logger(__name__)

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
                dlq = DLQConsumer(
                    js,
                    lambda: get_session_factory,
                    ack_wait_seconds=settings.dlq_ack_wait_seconds if hasattr(settings, "dlq_ack_wait_seconds") else 30,
                )
                await dlq.start()
        except Exception as e:
            logger.error("DLQ consumer error", error=str(e), exc_info=True)
            sys.exit(1)

    asyncio.run(run_dlq())


if __name__ == "__main__":
    cli()
