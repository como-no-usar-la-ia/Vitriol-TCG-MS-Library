"""Configuration for Library Service using pydantic-settings."""

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import SettingsConfigDict

from mtcg_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    """Library Service settings.

    Extends BaseServiceSettings with Library-specific configuration.
    """

    model_config = SettingsConfigDict(
        env_prefix="",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database - reads from DATABASE_URL env var
    database_url: str = Field(
        default_factory=lambda: os.environ.get(
            "DATABASE_URL",
            "postgresql+asyncpg://__REDACTADO_URL_CON_CREDENCIAL_DE_MICROSERVICES_SEAR__@localhost:5432/mtcg"
        ),
        description="PostgreSQL connection URL with async driver",
    )

    # NATS JetStream Settings - reads from LIBRARY_NATS_* env vars
    nats_max_deliver: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_NATS_MAX_DELIVER", "10")),
        description="Maximum delivery attempts for messages",
    )
    nats_backoff_period: float = Field(
        default_factory=lambda: float(os.environ.get("LIBRARY_NATS_BACKOFF_PERIOD", "1.0")),
        description="Backoff period in seconds for retries",
    )
    nats_ack_wait_seconds: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_NATS_ACK_WAIT_SECONDS", "30")),
        description="Ack wait time for consumer in seconds",
    )

    # Outbox Relay - reads from LIBRARY_OUTBOX_RELAY_* env vars
    outbox_relay_interval_seconds: float = Field(
        default_factory=lambda: float(os.environ.get("LIBRARY_OUTBOX_RELAY_INTERVAL_SECONDS", "5.0")),
        description="Interval between outbox relay polls",
    )
    outbox_relay_batch_size: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_OUTBOX_RELAY_BATCH_SIZE", "50")),
        description="Maximum events to publish per batch",
    )
    outbox_relay_max_retries: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_OUTBOX_RELAY_MAX_RETRIES", "3")),
        description="Maximum retry attempts for failed publishing",
    )
    outbox_max_retry_count: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_OUTBOX_MAX_RETRY_COUNT", "5")),
        description="Maximum retry count before moving message to poison table",
    )

    # Consumer - reads from LIBRARY_CONSUMER_* env vars
    consumer_fetch_size: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_CONSUMER_FETCH_SIZE", "10")),
        description="Number of messages to fetch per batch",
    )
    consumer_timeout_ms: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_CONSUMER_TIMEOUT_MS", "5000")),
        description="Timeout for consumer fetch in milliseconds",
    )

    # DLQ Consumer - reads from LIBRARY_DLQ_* env vars
    dlq_consumer_fetch_size: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_DLQ_CONSUMER_FETCH_SIZE", "10")),
        description="Number of DLQ messages to fetch per batch",
    )
    dlq_ack_wait_seconds: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_DLQ_ACK_WAIT_SECONDS", "30")),
        description="Ack wait time for DLQ consumer in seconds",
    )
    dlq_monitor_interval_seconds: float = Field(
        default_factory=lambda: float(os.environ.get("LIBRARY_DLQ_MONITOR_INTERVAL_SECONDS", "60.0")),
        description="Interval between DLQ monitoring checks",
    )
    dlq_poison_message_limit: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_DLQ_POISON_MESSAGE_LIMIT", "100")),
        description="Maximum poison messages to move at once",
    )

    # API override - reads from API_PORT and API_WORKERS env vars
    api_port: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_API_PORT", os.environ.get("API_PORT", "8002"))),
        description="Library service API port",
    )
    api_workers: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_API_WORKERS", "1")),
        description="Number of API workers",
    )

    # Logging - reads from LIBRARY_LOG_FORMAT and ENVIRONMENT env vars
    log_format: Literal["json", "text"] = Field(
        default_factory=lambda: os.environ.get("LIBRARY_LOG_FORMAT", "json"),  # type: ignore
        description="Log format (json or text)",
    )
    environment: str = Field(
        default_factory=lambda: os.environ.get("ENVIRONMENT", "development"),
        description="Environment (development, staging, production)",
    )

    # Multi-tenancy - reads from LIBRARY_DEFAULT_TENANT_ID env var
    default_tenant_id: str = Field(
        default_factory=lambda: os.environ.get("LIBRARY_DEFAULT_TENANT_ID", "default"),
        description="Default tenant ID",
    )

    # Rate Limiting - reads from LIBRARY_RATE_LIMIT_* env vars
    rate_limit_per_tenant: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_RATE_LIMIT_PER_TENANT", "60")),
        description="Rate limit per tenant",
    )
    rate_limit_burst_allowance: int = Field(
        default_factory=lambda: int(os.environ.get("LIBRARY_RATE_LIMIT_BURST_ALLOWANCE", "10")),
        description="Rate limit burst allowance",
    )

    # Rules Service URL - reads from LIBRARY_RULES_SERVICE_URL env var
    rules_service_url: str = Field(
        default_factory=lambda: os.environ.get("LIBRARY_RULES_SERVICE_URL", "http://localhost:8007"),
        description="Rules service base URL for deck validation",
    )

    # Vector Service URL - reads from LIBRARY_VECTOR_SERVICE_URL env var
    vector_service_url: str = Field(
        default_factory=lambda: os.environ.get("LIBRARY_VECTOR_SERVICE_URL", "http://localhost:8006"),
        description="Vector service base URL for semantic search",
    )

    # Service client settings
    service_timeout_seconds: float = Field(
        default_factory=lambda: float(os.environ.get("LIBRARY_SERVICE_TIMEOUT_SECONDS", "30.0")),
        description="Timeout for calls to downstream services (seconds)",
    )

    def get_nats_client_id(self) -> str:
        """Get NATS client ID, generating if not set."""
        return super().get_nats_client_id(service_name="library")


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
