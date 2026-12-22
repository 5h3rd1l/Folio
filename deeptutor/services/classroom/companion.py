"""Local single-worker Gmail watch. Pub/Sub messages are hints, never commands."""

import asyncio
import base64
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import os
import re
import shutil
import time

import httpx

from .oauth import ClassroomAuth, get_classroom_auth, read_private_json, write_private_json
from .sync import followed_course_ids
from .timing import wait_for_work

SCOPES = [
    "https://www.googleapis.com/auth/gmail.metadata",
    "https://www.googleapis.com/auth/pubsub",
]
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
PUBSUB = "https://pubsub.googleapis.com/v1"
sync_lock = asyncio.Lock()
wake = asyncio.Event()
status = "Off"
indexing_warning = False
access_warning = False


def credentials():
    return ClassroomAuth(get_classroom_auth().root / "companion")


def config():
    return [
        os.environ.get("DEEPTUTOR_" + key, "").strip()
        for key in ("GMAIL_TOPIC", "GMAIL_SUBSCRIPTION", "GMAIL_LABEL")
    ]


def available():
    from deeptutor.services.auth import AUTH_ENABLED

    topic, sub, label = config()
    return bool(
        not AUTH_ENABLED
        and label
        and all(
            re.fullmatch(r"projects/[a-z0-9-]+/" + kind + r"/[A-Za-z][A-Za-z0-9._~-]{2,254}", value)
            for kind, value in (("topics", topic), ("subscriptions", sub))
        )
    )


def state_path():
    return credentials().root / "watch.json"


def state():
    return read_private_json(state_path()) or {}


def enabled():
    return state().get("config") == config() and available()


async def request(http, auth, url, body=None):
    token = await auth.get_access_token()
    response = await http.request(
        "GET" if body is None else "POST",
        url,
        headers={"Authorization": f"Bearer {token}"},
        json=body,
    )
    response.raise_for_status()
    return response.json() if response.content else {}


async def renew(http, auth, saved):
    topic, _, label = config()
    labels = await request(http, auth, GMAIL + "/labels")
    label_id = next(
        (v["id"] for v in labels["labels"] if v["name"] == label and v["type"] == "user"), None
    )
    if not label_id:
        raise ValueError("Missing Gmail label")
    result = await request(
        http,
        auth,
        GMAIL + "/watch",
        {"topicName": topic, "labelIds": [label_id], "labelFilterBehavior": "INCLUDE"},
    )
    saved["renew"] = min(time.time() + 86400, int(result["expiration"]) / 1000 - 3600)
    write_private_json(state_path(), saved)


async def reconcile():
    from fastapi import BackgroundTasks

    from deeptutor.api.routers.classroom import classroom_sync

    tasks = BackgroundTasks()
    result = await classroom_sync(tasks)
    # Indexing is downstream of durable delivery. Retry it on the next normal sync.
    global indexing_warning, access_warning
    indexing_warning = result.get("indexing_failed", False)
    access_warning = result.get("sync_warnings", False)
    try:
        await tasks()
    except Exception:
        indexing_warning = True
    if result.get("delivery_failed", result["errors"]):
        raise RuntimeError("Incomplete sync")
    count = result["files_downloaded"]
    if count and (notify := shutil.which("notify-send")):
        try:
            process = await asyncio.create_subprocess_exec(
                notify,
                "Folio",
                f"Downloaded {count} new Classroom file(s).",
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(process.wait(), 5)
        except TimeoutError:
            process.kill()
            await process.wait()
        except OSError:
            pass
    return count


async def cycle(http, auth, saved):
    global status
    if not followed_course_ids():
        status = "Choose courses to follow"
        return 300
    if time.time() >= saved.get("fallback", 0):
        status = "Checking followed courses"
        await reconcile()
        saved["fallback"] = time.time() + 6 * 3600
        saved["last"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        write_private_json(state_path(), saved)
    if time.time() >= saved.get("renew", 0):
        status = "Registering Gmail watch"
        await renew(http, auth, saved)
    url = PUBSUB + "/" + config()[1]
    status = "Listening"
    batch = await request(http, auth, url + ":pull", {"maxMessages": 100})
    messages = batch.get("receivedMessages", [])
    if not messages:
        return min(30, max(1, min(saved["renew"], saved["fallback"]) - time.time()))
    newest = saved.get("history", 0)
    for item in messages:
        try:
            payload = json.loads(base64.urlsafe_b64decode(item["message"]["data"] + "==="))
            history = int(payload["historyId"])
            if 0 < history < 2**64:
                newest = max(newest, history)
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    if newest > saved.get("history", 0):
        status = "Syncing after Gmail notification"
        await reconcile()
        saved.update(history=newest, last=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        write_private_json(state_path(), saved)
    await request(http, auth, url + ":acknowledge", {"ackIds": [m["ackId"] for m in messages]})
    return 1


async def run():
    global status
    auth = credentials()
    delay = 5
    async with httpx.AsyncClient(timeout=65) as http:
        while True:
            wake.clear()
            wait = None
            try:
                if enabled() and auth.is_authenticated and get_classroom_auth().is_authenticated:
                    wait = await cycle(http, auth, state())
                    delay = 5
                else:
                    status = "Off"
            except Exception as exc:
                code = (
                    exc.response.status_code
                    if isinstance(exc, httpx.HTTPStatusError)
                    else type(exc).__name__
                )
                if (
                    code in (401, 403)
                    or isinstance(exc, PermissionError)
                    or getattr(exc, "status_code", 0) == 401
                ):
                    wait = 900
                    status = "Check Google access and reconnect if revoked. Retrying in 15 min."
                else:
                    wait = delay
                    if code == 429:
                        from deeptutor.services.llm.error_mapping import parse_retry_after_seconds

                        wait = max(
                            60,
                            delay,
                            parse_retry_after_seconds(exc.response.headers.get("Retry-After")) or 0,
                        )
                    status = f"Classroom check failed ({code}). Retrying in {wait:.0f}s"
                delay = min(900, delay * 2)
            await wait_for_work(wake, wait)


@asynccontextmanager
async def lifespan():
    global worker
    worker = asyncio.create_task(run()) if available() else None
    try:
        yield
    finally:
        await halt()


worker = None
control = asyncio.Lock()


async def halt():
    global worker
    if worker:
        async with sync_lock:
            worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        worker = None


async def toggle(on):
    global worker, status
    async with control:
        await halt()
        auth = credentials()
        if on:
            write_private_json(state_path(), {"config": config()})
            status = "Starting"
            worker = asyncio.create_task(run())
            return True
        had_watch = state_path().exists()
        state_path().unlink(missing_ok=True)
        status = "Off"
        stopped = True
        if had_watch and auth.is_authenticated:
            try:
                async with httpx.AsyncClient(timeout=10) as http:
                    await request(http, auth, GMAIL + "/stop", {})
            except Exception:
                stopped = False
                status = "Off locally. Google watch may continue until expiry."
        auth.sign_out()
        return stopped
