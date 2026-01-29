"""Configuration for Library Service using pydantic-settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings."""

    model_config = SettingsConfigDict(
        env_prefix="",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://__REDACTADO_URL_CON_CREDENCIAL_DE_MICROSERVICES_SEAR__@localhost:5432/mtcg",
        description="PostgreSQL connection URL with asyncpg driver",
    )

    # NATS
    nats_url: str = Field(
        default="__REDACTADO_NATS_USER_PASS__//localhost:4222",
        description="NATS server URL",
    )
    nats_client_id: str | None = Field(
        default=None,
        description="NATS client ID (auto-generated if not provided)",
    )

    # NATS JetStream Settings
    nats_max_deliver: int = Field(
        default=10,
        description="Maximum delivery attempts for messages",
    )
    nats_backoff_period: float = Field(
        default=1.0,
        description="Backoff period in seconds for retries",
    )

    # Outbox Relay
    outbox_relay_interval_seconds: float = Field(
        default=5.0,
        description="Interval between outbox relay polls",
    )
    outbox_relay_batch_size: int = Field(
        default=50,
        description="Maximum events to publish per batch",
    )
    outbox_relay_max_retries: int = Field(
        default=3,
        description="Maximum retry attempts for failed publishing",
    )

    # Consumer
    consumer_fetch_size: int = Field(
        default=10,
        description="Number of messages to fetch per batch",
    )
    consumer_timeout_ms: int = Field(
        default=5000,
        description="Timeout for consumer fetch in milliseconds",
    )

    # DLQ Consumer
    dlq_consumer_fetch_size: int = Field(
        default=10,
        description="Number of DLQ messages to fetch per batch",
    )
    dlq_monitor_interval_seconds: float = Field(
        default=60.0,
        description="Interval between DLQ monitoring checks",
    )
    dlq_poison_message_limit: int = Field(
        default=100,
        description="Maximum poison messages to move at once",
    )

    # API
    api_host: str = Field(
        default="0.0.0.0",
        description="API server host",
    )
    api_port: int = Field(
        default=8002,
        description="API server port",
    )
    api_workers: int = Field(
        default=1,
        description="Number of worker processes",
    )

    # Logging
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        description="Logging level",
    )
    log_format: Literal["json", "text"] = Field(
        default="json",
        description="Log output format",
    )

    # Multi-tenancy
    default_tenant_id: str = Field(
        default="default",
        description="Default tenant ID",
    )

    # Rate Limiting
    rate_limit_per_tenant: int = Field(
        default=60,
        description="Requests per minute per tenant (0 = unlimited)",
    )
    rate_limit_burst_allowance: int = Field(
        default=10,
        description="Allow __REDACTADO_INTERNAL_API_SECRET__ bursts above the rate limit",
    )


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
