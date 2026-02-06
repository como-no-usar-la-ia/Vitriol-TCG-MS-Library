"""Configuration for Library Service using pydantic-settings."""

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

    # Database - override with async driver
    database_url: str = "postgresql+asyncpg://__REDACTADO_URL_CON_CREDENCIAL_DE_MICROSERVICES_SEAR__@localhost:5432/mtcg"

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

    # API override
    api_port: int = 8002
    api_workers: int = 1

    # Logging
    log_format: Literal["json", "text"] = "json"
    environment: str = "development"

    # Multi-tenancy
    default_tenant_id: str = "default"

    # Rate Limiting
    rate_limit_per_tenant: int = 60
    rate_limit_burst_allowance: int = 10

    def get_nats_client_id(self) -> str:
        """Get NATS client ID, generating if not set."""
        return super().get_nats_client_id(service_name="library")


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
