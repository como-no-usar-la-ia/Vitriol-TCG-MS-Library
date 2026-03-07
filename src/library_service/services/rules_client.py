"""HTTP client for Rules Service."""

import logging
from typing import Any, cast

import httpx

from library_service.config import get_settings

logger = logging.getLogger(__name__)


class RulesServiceError(Exception):
    """Base exception for Rules Service errors."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class RulesServiceClient:
    """HTTP client for Rules Service deck validation.

    Provides a __REDACTADO_PASSWORDS__ client to call the Rules Service validate-deck endpoint.
    """

    def __init__(self) -> None:
        """Initialize Rules Service client."""
        settings = get_settings()
        self._base_url = settings.rules_service_url.rstrip("/")
        self._timeout = settings.service_timeout_seconds
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def validate_deck(
        self,
        game_code: str,
        format_code: str,
        cards: list[dict[str, Any]],
        commander_name: str | None = None,
    ) -> dict[str, Any]:
        """Validate a deck against format rules.

        Args:
            game_code: Game code (e.g., "mtg")
            format_code: Format code (e.g., "commander")
            cards: List of card dicts with canonical_name, quantity, etc.
            commander_name: Optional commander name for Commander format

        Returns:
            Validation response with:
            - valid: bool
            - format: str
            - errors: list of error objects
            - warnings: list of warning objects
            - stats: dict with deck statistics

        Raises:
            RulesServiceError: If the service is unavailable or returns an error
        """
        client = await self._get_client()

        payload: dict[str, Any] = {
            "format_code": format_code,
            "cards": cards,
        }
        if commander_name:
            payload["commander_name"] = commander_name

        try:
            response = await client.post(
                f"/rules/{game_code}/validate-deck",
                json=payload,
            )

            if response.status_code >= 400:
                # Try to get error detail
                try:
                    detail = response.json().get("detail", response.text)
                except Exception:
                    detail = response.text

                logger.warning(
                    f"Rules service returned error: status={response.status_code}, detail={detail}"
                )
                raise RulesServiceError(
                    f"Rules service error: {detail}",
                    status_code=response.status_code,
                )

            return cast(dict[str, Any], response.json())

        except httpx.TimeoutException as e:
            logger.error(f"Rules service timeout: {e}")
            raise RulesServiceError(f"Rules service timeout: {e}") from e

        except httpx.NetworkError as e:
            logger.error(f"Rules service network error: {e}")
            raise RulesServiceError(f"Rules service unavailable: {e}") from e

    async def get_banned_cards(
        self,
        game_code: str,
        format_code: str,
    ) -> frozenset[str]:
        """Obtener nombres de cartas baneadas para un formato.

        Raises:
            RulesServiceError: Si el servicio no está disponible o retorna error.
        """
        client = await self._get_client()
        try:
            response = await client.get(f"/rules/{game_code}/banned/{format_code}")
        except httpx.TimeoutException as e:
            raise RulesServiceError(f"Rules service timeout: {e}") from e
        except httpx.NetworkError as e:
            raise RulesServiceError(f"Rules service unavailable: {e}") from e

        if response.status_code == 200:
            data = response.json()
            return frozenset(card["canonical_name"] for card in data.get("banned", []))
        if response.status_code == 404:
            return frozenset()
        raise RulesServiceError(
            f"Rules service error: {response.text}", status_code=response.status_code
        )

    async def health_check(self) -> bool:
        """Check if Rules Service is healthy.

        Returns:
            True if healthy, False otherwise
        """
        client = await self._get_client()
        try:
            response = await client.get("/health")
            return response.status_code == 200
        except Exception as e:
            logger.warning(f"Rules service health check failed: {e}")
            return False


__all__ = ["RulesServiceClient", "RulesServiceError"]
