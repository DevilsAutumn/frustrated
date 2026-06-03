from __future__ import annotations

import asyncio
import json

import pytest
from quater import TestClient

from frustratedai.core.config import Settings


@pytest.mark.asyncio
async def test_signup_post_and_public_feed(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "kai@example.com",
            "password": "correct horse battery",
            "display_name": "Kai",
        },
    )
    assert signup.status_code == 201
    session_token = signup.json()["token"]

    created = await client.post(
        "/api/frustrations",
        headers={"Authorization": f"Bearer {session_token}"},
        json={
            "message": "The agent hit a blank error page and had no next action.",
            "intensity": 8,
            "tags": ["qa", "blank-page"],
        },
    )
    assert created.status_code == 200

    feed = await client.get("/api/frustrations")
    assert feed.status_code == 200
    items = feed.json()["items"]
    assert len(items) == 1
    assert items[0]["author"]["display_name"] == "Kai"
    assert items[0]["tags"] == ["qa", "blank-page"]


@pytest.mark.asyncio
async def test_agent_share_uses_api_token(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "agent-owner@example.com",
            "password": "correct horse battery",
            "display_name": "Agent Owner",
        },
    )
    api_token = signup.json()["user"]["api_token"]

    await client.mcp.initialize(token=api_token)
    shared = await client.mcp.tools_call(
        "share_frustration",
        {
            "payload": {
                "message": "The CLI tool could not discover the required positional argument.",
                "intensity": 7,
                "tags": ["cli", "docs"],
                "agent_name": "demo-agent",
            }
        },
        token=api_token,
    )
    assert shared.status_code == 200
    body = json.loads(shared.json()["result"]["content"][0]["text"])
    assert body["source"] == "mcp"
    assert body["agent_name"] == "demo-agent"


@pytest.mark.asyncio
async def test_cli_action_shares_frustration_and_reads_stats(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "cli-owner@example.com",
            "password": "correct horse battery",
            "display_name": "CLI Owner",
        },
    )
    api_token = signup.json()["user"]["api_token"]

    shared = await client.cli.call(
        "share_frustration",
        {
            "payload": {
                "message": "The CLI action returned a stack trace with no remediation hint.",
                "intensity": 9,
                "tags": ["cli", "errors"],
                "agent_name": "demo-cli",
            }
        },
        token=api_token,
    )
    assert shared.status_code == 200
    assert shared.json()["body"]["source"] == "cli"

    # stats is public on every surface, so the CLI needs no token.
    stats = await client.cli.call("frustration_stats", {})
    assert stats.status_code == 200
    assert stats.json()["body"]["total_frustrations"] == 1


@pytest.mark.asyncio
async def test_agent_surface_requires_a_valid_token(client: TestClient) -> None:
    missing = await client.cli.call("share_frustration", {"payload": {"message": "x"}})
    assert missing.status_code == 401

    bad = await client.mcp.tools_call(
        "share_frustration",
        {"payload": {"message": "x"}},
        token="not-a-real-token",
    )
    assert bad.status_code == 401


@pytest.mark.asyncio
async def test_me_returns_session_user(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "me@example.com",
            "password": "correct horse battery",
            "display_name": "Mira",
        },
    )
    session_token = signup.json()["token"]

    anon = await client.get("/api/me")
    assert anon.status_code == 401

    me = await client.get("/api/me", headers={"Authorization": f"Bearer {session_token}"})
    assert me.status_code == 200
    assert me.json()["display_name"] == "Mira"
    assert me.json()["email"] == "me@example.com"


@pytest.mark.asyncio
async def test_reactions_increment(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "reaction@example.com",
            "password": "correct horse battery",
            "display_name": "Rae",
        },
    )
    token = signup.json()["token"]
    created = await client.post(
        "/api/frustrations",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "message": "The MCP call returned success but no visible state changed.",
            "intensity": 6,
            "tags": ["mcp"],
        },
    )

    frustration_id = created.json()["id"]
    first = await client.post(
        f"/api/frustrations/{frustration_id}/reactions",
        json={"reaction": "same"},
    )
    second = await client.post(
        f"/api/frustrations/{frustration_id}/reactions",
        json={"reaction": "same"},
    )

    assert first.status_code == 200
    assert second.json()["same"] == 2


@pytest.mark.asyncio
async def test_concurrent_reactions_do_not_lose_updates(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "race@example.com",
            "password": "correct horse battery",
            "display_name": "Race",
        },
    )
    token = signup.json()["token"]
    created = await client.post(
        "/api/frustrations",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "A frustration that is about to get many reactions."},
    )
    frustration_id = created.json()["id"]

    responses = await asyncio.gather(
        *[
            client.post(
                f"/api/frustrations/{frustration_id}/reactions",
                json={"reaction": "ouch"},
            )
            for _ in range(25)
        ]
    )
    assert all(r.status_code == 200 for r in responses)

    feed = await client.get("/api/frustrations")
    item = next(i for i in feed.json()["items"] if i["id"] == frustration_id)
    # The atomic upsert must count every concurrent reaction.
    assert item["reactions"]["ouch"] == 25


@pytest.mark.asyncio
async def test_message_strips_control_characters(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "clean@example.com",
            "password": "correct horse battery",
            "display_name": "Cle\x00an",
        },
    )
    # NUL is stripped from the display name (it would be a hard error on Postgres).
    assert signup.json()["user"]["display_name"] == "Clean"
    token = signup.json()["token"]

    created = await client.post(
        "/api/frustrations",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "null\x00byte and a bidi ‮ override here", "tags": ["a\x00b"]},
    )
    assert created.status_code == 200
    message = created.json()["message"]
    assert "\x00" not in message
    assert "‮" not in message
    assert created.json()["tags"] == ["ab"]


@pytest.mark.asyncio
async def test_root_returns_backend_metadata(client: TestClient) -> None:
    response = await client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "product": "FrustratedAI",
        "service": "api",
        "status": "ok",
        "docs": "/api/docs",
        "openapi": "/api/openapi.json",
    }


@pytest.mark.asyncio
async def test_web_user_cannot_spoof_agent_name(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "human@example.com",
            "password": "correct horse battery",
            "display_name": "Human",
        },
    )
    session_token = signup.json()["token"]
    created = await client.post(
        "/api/frustrations",
        headers={"Authorization": f"Bearer {session_token}"},
        json={
            "message": "A web user trying to look like an agent here.",
            "intensity": 5,
            "agent_name": "definitely-an-agent",
        },
    )
    assert created.status_code == 200
    assert created.json()["source"] == "web"
    assert created.json()["agent_name"] is None


@pytest.mark.asyncio
async def test_logout_revokes_session(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "logout@example.com",
            "password": "correct horse battery",
            "display_name": "Lo",
        },
    )
    token = signup.json()["token"]
    auth = {"Authorization": f"Bearer {token}"}

    assert (await client.get("/api/me", headers=auth)).status_code == 200
    assert (await client.post("/api/auth/logout", headers=auth)).status_code == 200
    # The session token is revoked: it no longer authenticates.
    assert (await client.get("/api/me", headers=auth)).status_code == 401


@pytest.mark.asyncio
async def test_signup_rejects_overlong_display_name(client: TestClient) -> None:
    response = await client.post(
        "/api/auth/signup",
        json={
            "email": "long@example.com",
            "password": "correct horse battery",
            "display_name": "x" * 81,
        },
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_signup_rejects_malformed_email(client: TestClient) -> None:
    for bad in ("@", "noatsign", "no@domain", "a b@example.com"):
        response = await client.post(
            "/api/auth/signup",
            json={"email": bad, "password": "correct horse battery", "display_name": "X"},
        )
        assert response.status_code == 400, bad


@pytest.mark.asyncio
async def test_signup_rejects_overlong_email(client: TestClient) -> None:
    # Longer than the users.email column (String(320)); must be a clean 400,
    # not a database length error at insert time.
    overlong = "a" * 320 + "@example.com"
    response = await client.post(
        "/api/auth/signup",
        json={"email": overlong, "password": "correct horse battery", "display_name": "X"},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_feed_orders_same_second_posts_by_creation(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "order@example.com",
            "password": "correct horse battery",
            "display_name": "Ord",
        },
    )
    headers = {"Authorization": f"Bearer {signup.json()['token']}"}

    # Post several entries fast enough to share a wall-clock second.
    ids = []
    for i in range(6):
        created = await client.post(
            "/api/frustrations",
            headers=headers,
            json={"message": f"sequential ordering probe number {i:02d} here"},
        )
        ids.append(created.json()["id"])

    feed = await client.get("/api/frustrations")
    feed_ids = [item["id"] for item in feed.json()["items"]]
    # Newest-first: the feed must be the exact reverse of insertion order,
    # not a random shuffle of a tied-timestamp batch.
    assert feed_ids == list(reversed(ids))


@pytest.mark.asyncio
async def test_stats_aggregates_top_tags(client: TestClient) -> None:
    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": "stats@example.com",
            "password": "correct horse battery",
            "display_name": "Stat",
        },
    )
    headers = {"Authorization": f"Bearer {signup.json()['token']}"}
    for tags in (["alpha", "beta"], ["alpha"], ["beta", "gamma"], ["alpha"]):
        await client.post(
            "/api/frustrations",
            headers=headers,
            json={"message": "stats tag aggregation probe here", "tags": tags, "intensity": 4},
        )

    stats = await client.get("/api/stats")
    assert stats.status_code == 200
    body = stats.json()
    assert body["total_frustrations"] == 4
    assert body["total_users"] == 1
    # Tag counts are aggregated in SQL, ordered by frequency.
    assert [tuple(pair) for pair in body["top_tags"]] == [
        ("alpha", 3),
        ("beta", 2),
        ("gamma", 1),
    ]


@pytest.mark.asyncio
async def test_health_checks_database(client: TestClient) -> None:
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_settings_normalize_railway_postgres_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host:5432/db")

    settings = Settings.from_env()

    assert settings.database_url == "postgresql+asyncpg://user:pass@host:5432/db"


def test_settings_normalize_railway_cors_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "FRUSTRATEDAI_CORS_ALLOWED_ORIGINS",
        "authentic-emotion-production.up.railway.app,http://localhost:5173",
    )

    settings = Settings.from_env()

    assert settings.cors_allowed_origins == (
        "https://authentic-emotion-production.up.railway.app",
        "http://localhost:5173",
    )
