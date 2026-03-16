"""HTTP client para Vector Service (búsqueda semántica)."""

import logging
from typing import Any, cast

import httpx

from library_service.config import get_settings

logger = logging.getLogger(__name__)


class VectorServiceError(Exception):
    """Excepción base para errores del Vector Service."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class VectorServiceClient:
    """HTTP client para el Vector Service (búsqueda semántica de cartas).

    Permite buscar cartas por similitud semántica usando embeddings E5 multilingual.
    """

    def __init__(self) -> None:
        settings = get_settings()
        self._base_url = settings.vector_service_url.rstrip("/")
        self._timeout = settings.service_timeout_seconds
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
            )
        return self._client

    async def close(self) -> None:
        """Cerrar el cliente HTTP."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def search(
        self,
        query: str,
        colors: list[str] | None = None,
        color_mode: str = "subset",
        legal_in: str | None = None,
        limit: int = 30,
        min_similarity: float = 0.72,
    ) -> list[dict[str, Any]]:
        """Buscar cartas por similitud semántica.

        Args:
            query: Texto de búsqueda (oracle text, descripción del arquetipo, etc.)
            colors: Lista de colores WUBRG para filtrar (None = sin filtro)
            color_mode: "subset" para filtrar cartas que solo usan esos colores
            legal_in: Formato en el que deben ser legales (ej: "commander")
            limit: Número máximo de resultados
            min_similarity: Umbral mínimo de similaridad (0-1)

        Returns:
            Lista de dicts con: id, canonical_name, set_code, rarity, type_line,
            mana_cost, image_uri, similarity

        Raises:
            VectorServiceError: Si el servicio no está disponible o retorna error
        """
        client = await self._get_client()

        payload: dict[str, Any] = {
            "query": query,
            "limit": limit,
            "min_similarity": min_similarity,
            "color_mode": color_mode,
        }
        if colors is not None:
            payload["colors"] = colors
        if legal_in is not None:
            payload["legal_in"] = [legal_in] if isinstance(legal_in, str) else legal_in

        try:
            response = await client.post("/vector/search", json=payload)

            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except Exception:
                    detail = response.text
                logger.warning(
                    f"Vector service returned error: status={response.status_code}, detail={detail}"
                )
                raise VectorServiceError(
                    f"Vector service error: {detail}",
                    status_code=response.status_code,
                )

            data = response.json()
            return cast(list[dict[str, Any]], data.get("results", []))

        except httpx.TimeoutException as e:
            logger.error(f"Vector service timeout: {e}")
            raise VectorServiceError(f"Vector service timeout: {e}") from e

        except httpx.NetworkError as e:
            logger.error(f"Vector service network error: {e}")
            raise VectorServiceError(f"Vector service unavailable: {e}") from e


__all__ = ["VectorServiceClient", "VectorServiceError"]
