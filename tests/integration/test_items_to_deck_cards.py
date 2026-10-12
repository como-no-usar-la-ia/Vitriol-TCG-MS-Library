"""VIT-106: e2e add_item -> deck_card contra PostgreSQL real.

Cubre el flujo del board (VIT-105): escanear cartas con deck_id (single y
batch) debe reflejarlas en GET /decks/{id}/cards. Aislamiento por
(tenant fijo, user_id unico por test) + limpieza explicita de decks.
"""

import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


async def _get_or_create_mtg_game(session: AsyncSession) -> str:
    result = await session.execute(text("SELECT id FROM game WHERE code = 'mtg'"))
    row = result.first()
    if row:
        return str(row[0])

    game_id = str(uuid.uuid4())
    await session.execute(
        text("""
            INSERT INTO game (id, code, name, is_active, created_at, updated_at)
            VALUES (:gid, 'mtg', 'Magic: The Gathering', true, NOW(), NOW())
            ON CONFLICT (code) DO NOTHING
        """),
        {"gid": game_id},
    )
    await session.commit()
    result = await session.execute(text("SELECT id FROM game WHERE code = 'mtg'"))
    return str(result.scalar_one())


async def _create_test_catalog_item(session: AsyncSession, name: str, game_id: str) -> str:
    item_id = str(uuid.uuid4())
    await session.execute(
        text("""
            INSERT INTO catalog_item
                (id, game_id, canonical_name, set_code, collector_number,
                 attributes, is_reprint, is_digital, created_at, updated_at)
            VALUES (:id, :game_id, :name, 'TEST-V106', :num, '{}', false, false, NOW(), NOW())
        """),
        {
            "id": item_id,
            "game_id": game_id,
            "name": name,
            "num": f"106-{uuid.uuid4().hex[:6]}",
        },
    )
    await session.commit()
    return item_id


@pytest_asyncio.fixture
async def integration_http_client(
    integration_db_session: AsyncSession,
    integration_tenant_id: uuid.UUID,
    integration_user_id: str,
) -> AsyncGenerator[AsyncClient, None]:
    """HTTP client real (ASGI) con la session de integracion sobreescrita."""
    from library_service.api.dependencies import get_db_session
    from library_service.main import app

    async def override_get_db_session():
        yield integration_db_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={
                "X-Tenant-ID": str(integration_tenant_id),
                "X-User-ID": integration_user_id,
            },
        ) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def cleanup_test_decks(
    integration_db_session: AsyncSession,
    integration_cleanup_library_data,
) -> AsyncGenerator[list[str], None]:
    """Borra los decks creados por el test.

    Depende de integration_cleanup_library_data para correr ANTES de que
    esa fixture borre los catalog_item de test.
    """
    deck_ids: list[str] = []
    yield deck_ids
    for deck_id in deck_ids:
        await integration_db_session.execute(
            text("DELETE FROM deck_card WHERE deck_id = :d"), {"d": deck_id}
        )
        await integration_db_session.execute(
            text("DELETE FROM deck WHERE id = :d"), {"d": deck_id}
        )
    await integration_db_session.commit()


async def test_add_item_with_deck_id_creates_deck_card_e2e(
    integration_db_session: AsyncSession,
    integration_http_client: AsyncClient,
    cleanup_test_decks: list[str],
) -> None:
    """POST /library/items con deck_id -> GET /decks/{id}/cards muestra la carta."""
    game_id = await _get_or_create_mtg_game(integration_db_session)
    catalog_item_id = await _create_test_catalog_item(
        integration_db_session, "V106 E2E Card", game_id
    )

    resp = await integration_http_client.post(
        "/decks", json={"name": "V106 E2E Deck", "game_id": game_id}
    )
    assert resp.status_code == 201
    deck_id = resp.json()["id"]
    cleanup_test_decks.append(deck_id)

    resp = await integration_http_client.post(
        "/library/items",
        json={"catalog_card_id": catalog_item_id, "quantity": 2, "deck_id": deck_id},
    )
    assert resp.status_code == 201

    resp = await integration_http_client.get(f"/decks/{deck_id}/cards")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["quantity"] == 2
    assert data["items"][0]["owned_count"] == 2

    # Segundo POST de la misma carta -> incrementa quantity, no duplica fila
    resp = await integration_http_client.post(
        "/library/items",
        json={"catalog_card_id": catalog_item_id, "quantity": 1, "deck_id": deck_id},
    )
    assert resp.status_code == 201

    resp = await integration_http_client.get(f"/decks/{deck_id}/cards")
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["quantity"] == 3
    assert data["items"][0]["owned_count"] == 3


async def test_batch_scan_with_deck_id_populates_deck_cards_e2e(
    integration_db_session: AsyncSession,
    integration_http_client: AsyncClient,
    cleanup_test_decks: list[str],
) -> None:
    """Repro del board: escaneo en lote para un mazo llena la decklist."""
    game_id = await _get_or_create_mtg_game(integration_db_session)
    card_a = await _create_test_catalog_item(integration_db_session, "V106 Batch A", game_id)
    card_b = await _create_test_catalog_item(integration_db_session, "V106 Batch B", game_id)

    resp = await integration_http_client.post(
        "/decks", json={"name": "V106 Batch Deck", "game_id": game_id}
    )
    assert resp.status_code == 201
    deck_id = resp.json()["id"]
    cleanup_test_decks.append(deck_id)

    resp = await integration_http_client.post(
        "/library/items/batch",
        json={
            "items": [
                {"catalog_card_id": card_a, "quantity": 2, "deck_id": deck_id},
                {"catalog_card_id": card_b, "quantity": 1, "deck_id": deck_id},
                {"catalog_card_id": card_a, "quantity": 2, "deck_id": deck_id},
            ]
        },
    )
    assert resp.status_code == 200
    assert resp.json()["errors"] == []

    resp = await integration_http_client.get(f"/decks/{deck_id}/cards")
    data = resp.json()
    assert data["total"] == 2
    by_card = {i["catalog_item_id"]: i for i in data["items"]}
    assert by_card[card_a]["quantity"] == 4
    assert by_card[card_a]["owned_count"] == 4
    assert by_card[card_b]["quantity"] == 1
    assert by_card[card_b]["owned_count"] == 1
