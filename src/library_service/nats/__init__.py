"""NATS integration for Library Service."""

from library_service.nats.client import NatsService
from library_service.nats.consumer import CatalogResolvedConsumer
from library_service.nats.dlq_consumer import DLQConsumer
from library_service.nats.handlers import CatalogResolvedHandler
from library_service.nats.manager import NatsServiceManager
from library_service.nats.publisher import OutboxRelay

__all__ = [
    "NatsService",
    "NatsServiceManager",
    "CatalogResolvedConsumer",
    "CatalogResolvedHandler",
    "OutboxRelay",
    "DLQConsumer",
]
