import base64
import json
import time
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from deeptutor.services.classroom import companion as c
from deeptutor.services.classroom.companion import reconcile as real_reconcile
from deeptutor.services.classroom.oauth import SCOPES, ClassroomAuth, write_private_json


@pytest.fixture
def local(tmp_path, monkeypatch):
    auth = ClassroomAuth(tmp_path)
    monkeypatch.setattr(c, "get_classroom_auth", lambda: auth)
    monkeypatch.setattr(c, "followed_course_ids", lambda: ["math"])
    monkeypatch.setattr(c, "reconcile", AsyncMock(return_value=2))
    monkeypatch.setattr(c, "status", "Off")
    monkeypatch.setenv("DEEPTUTOR_GMAIL_LABEL", "School")
    monkeypatch.setenv("DEEPTUTOR_GMAIL_TOPIC", "projects/demo/topics/gmail")
    monkeypatch.setenv("DEEPTUTOR_GMAIL_SUBSCRIPTION", "projects/demo/subscriptions/classroom")
    write_private_json(
        c.credentials().tokens_path,
        {"access_token": "test", "expiry": time.time() + 3600, "refresh_token": "test"},
    )
    return c.credentials()


def event(history):
    data = base64.b64encode(json.dumps({"historyId": history}).encode()).decode()
    return {"ackId": str(history), "message": {"data": data}}


def test_consent_separate(local, monkeypatch):
    from deeptutor.services import auth

    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    assert c.available() and not c.enabled()
    assert local.tokens_path != c.get_classroom_auth().tokens_path
    local.save_client({"client_id": "test.apps.googleusercontent.com", "client_secret": "fixture"})
    url = local.build_auth_url("http://localhost", scopes=c.SCOPES)
    assert parse_qs(urlparse(url).query)["scope"] == [" ".join(c.SCOPES)]
    assert not set(c.SCOPES).intersection(SCOPES)
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    assert not c.available()


@pytest.mark.asyncio
async def test_watch_fallback_and_delivery(local):
    calls = []

    def handle(req):
        calls.append(req.url.path)
        assert req.headers["authorization"] == "Bearer test"
        path = req.url.path
        if path.endswith("/labels"):
            return httpx.Response(
                200, json={"labels": [{"name": "School", "id": "L", "type": "user"}]}
            )
        if path.endswith("/watch"):
            assert json.loads(req.content) == {
                "labelIds": ["L"],
                "topicName": c.config()[0],
                "labelFilterBehavior": "INCLUDE",
            }
            return httpx.Response(200, json={"expiration": str(int((time.time() + 604800) * 1000))})
        if path.endswith(":pull"):
            return httpx.Response(200, json={"receivedMessages": [event(2), event(3)]})
        assert path.endswith(":acknowledge")
        assert json.loads(req.content) == {"ackIds": ["2", "3"]}
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await c.cycle(http, local, {})
        saved = c.state()
        assert saved["history"] == 3 and saved["renew"] <= time.time() + 86400
        assert c.reconcile.await_count == 2
        await c.cycle(http, local, saved)
        assert c.reconcile.await_count == 2
        saved["fallback"] = 0
        saved["renew"] = 0
        await c.cycle(http, local, saved)
        assert c.reconcile.await_count == 3
        assert sum(p.endswith("/watch") for p in calls) == 2


@pytest.mark.asyncio
async def test_failed_sync_does_not_ack(local, monkeypatch):
    pull = AsyncMock(return_value={"receivedMessages": [event(7)]})
    monkeypatch.setattr(c, "request", pull)
    c.reconcile.side_effect = RuntimeError("sync failed")
    future = time.time() + 500
    with pytest.raises(RuntimeError):
        await c.cycle(None, local, {"fallback": future, "renew": future})
    pull.assert_awaited_once()
    assert "history" not in c.state()


@pytest.mark.asyncio
async def test_revocation_still_stops_locally(local, monkeypatch):
    monkeypatch.setattr(c, "request", AsyncMock(side_effect=PermissionError()))
    write_private_json(c.state_path(), {"config": c.config()})
    assert not await c.toggle(False)
    assert not local.is_authenticated and not c.state()
    assert "expiry" in c.status


@pytest.mark.asyncio
async def test_start_listen_disconnect(local, monkeypatch):
    import asyncio

    from deeptutor.services import auth

    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    write_private_json(c.get_classroom_auth().tokens_path, {"refresh_token": "classroom"})
    listening = asyncio.Event()

    async def google(http, credentials, url, body=None):
        if url.endswith("/labels"):
            return {"labels": [{"type": "user", "name": "School", "id": "L"}]}
        if url.endswith("/watch"):
            return {"expiration": int((time.time() + 604800) * 1000)}
        if url.endswith(":pull"):
            listening.set()
            await asyncio.Future()
        assert url.endswith("/stop")
        return {}

    monkeypatch.setattr(c, "request", google)
    monkeypatch.setattr(c, "wake", asyncio.Event())
    async with c.lifespan():
        await c.toggle(True)
        await asyncio.wait_for(listening.wait(), 3)
        assert c.enabled()
        assert await c.toggle(False)
        assert not c.enabled() and not local.is_authenticated
        assert c.get_classroom_auth().is_authenticated


@pytest.mark.asyncio
async def test_indexing_failure_does_not_replay_download(local, monkeypatch):
    from deeptutor.api.routers import classroom
    from deeptutor.services.classroom import companion

    async def fail():
        raise RuntimeError("index unavailable")

    async def sync(tasks):
        tasks.add_task(fail)
        return dict(errors=[], delivery_failed=False, files_downloaded=0)

    monkeypatch.setattr(classroom, "classroom_sync", sync)
    monkeypatch.setattr(c, "indexing_warning", False)
    monkeypatch.setattr(c, "access_warning", False)
    # Use the original function rather than the fixture's sync stub.
    assert await real_reconcile() == 0
    assert companion.indexing_warning


@pytest.mark.asyncio
async def test_worker_wait_can_be_interrupted():
    import asyncio

    from deeptutor.services.classroom.timing import wait_for_work

    signal = asyncio.Event()
    await asyncio.wait_for(wait_for_work(signal, 0.01), 1)
    signal.clear()
    asyncio.get_running_loop().call_soon(signal.set)
    await asyncio.wait_for(wait_for_work(signal, 3600), 1)
