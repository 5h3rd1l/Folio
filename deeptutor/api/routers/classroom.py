"""Google Classroom integration API — OAuth2 flow and course sync."""

from __future__ import annotations

import html
import logging
from pathlib import Path
import shutil
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from deeptutor.services.classroom import companion, study
from deeptutor.services.classroom.client import ClassroomClient
from deeptutor.services.classroom.oauth import ClassroomAuth, get_classroom_auth
from deeptutor.services.classroom.sync import (
    CourseFolder,
    claim_courses,
    classroom_root,
    followed_course,
    followed_course_ids,
    followed_course_summaries,
    list_classroom_courses,
    set_followed_courses,
    sync_courses,
    unfollowed_courses,
)
from deeptutor.services.config.runtime_settings import load_system_settings

router = APIRouter()
# Google redirects the browser here without Folio's session; the single-use
# OAuth state minted by /login is what authorizes the request.
callback_router = APIRouter()
logger = logging.getLogger(__name__)


def _redirect_uri() -> str:
    port = load_system_settings().get("backend_port", 8001)
    return f"http://127.0.0.1:{port}/api/classroom/callback"


def _signed_in_client() -> ClassroomClient:
    auth = get_classroom_auth()
    if not auth.is_authenticated:
        raise HTTPException(status_code=401, detail="Not signed in to Google Classroom")
    return ClassroomClient(auth)


@router.get("/status")
async def classroom_status():
    auth = get_classroom_auth()
    return {"has_client": auth.has_client(), "authenticated": auth.is_authenticated}


@router.post("/client")
async def classroom_client(body: dict[str, Any]):
    """Store the OAuth client JSON downloaded from Google Cloud Console."""
    try:
        get_classroom_auth().save_client(body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"has_client": True}


@router.get("/login")
async def classroom_login():
    try:
        return {"auth_url": get_classroom_auth().build_auth_url(_redirect_uri())}
    except FileNotFoundError as e:
        raise HTTPException(status_code=400, detail=str(e))


@callback_router.get("/callback")
async def classroom_callback(
    state: str | None = None, code: str | None = None, error: str | None = None
):
    if error or not code or not state:
        reason = html.escape(error or "missing authorization code")
        return HTMLResponse(
            f"<h2>Google sign-in failed</h2><p>{reason}</p><p>You can close this tab.</p>",
            status_code=400,
        )
    try:
        await ClassroomAuth.complete_login(state, code)
    except PermissionError as e:
        return HTMLResponse(f"<h2>Sign-in rejected</h2><p>{html.escape(str(e))}</p>", 400)
    except Exception:
        logger.exception("Google token exchange failed")
        return HTMLResponse("<h2>Sign-in failed</h2><p>Token exchange failed.</p>", 502)
    companion.wake.set()
    return HTMLResponse(
        "<h2>Google Classroom connected</h2><p>You can close this tab and return to Folio.</p>"
        "<script>setTimeout(() => window.close(), 1500)</script>"
    )


@router.get("/companion")
async def companion_status():
    if not companion.available():
        return {"available": False}
    enabled = companion.enabled()
    status = companion.status
    if enabled and companion.access_warning:
        status += " · Some Classroom materials or Drive revisions were unavailable."
    if enabled and companion.indexing_warning:
        status += " · Search indexing incomplete. Downloads and notes continue."
    return {
        "available": True,
        "connected": companion.credentials().is_authenticated,
        "enabled": enabled,
        "status": status,
        "label": companion.config()[2],
        "last": companion.state().get("last"),
    }


@router.post("/companion/connect")
async def companion_connect():
    if not companion.available() or companion.enabled():
        raise HTTPException(
            409, "Configure the local companion and disable any current watch first"
        )
    _signed_in_client()
    auth = companion.credentials()
    auth.save_client(get_classroom_auth()._client())
    return {"auth_url": auth.build_auth_url(_redirect_uri(), scopes=companion.SCOPES)}


@router.post("/companion/{action}")
async def companion_control(action: str):
    if not companion.available() or action not in ("start", "stop"):
        raise HTTPException(400, "Companion unavailable")
    if action == "start":
        _signed_in_client()
        if not companion.credentials().is_authenticated:
            raise HTTPException(401, "Authorize Gmail first")
    await companion.toggle(action == "start")
    return await companion_status()


@router.post("/logout")
async def classroom_logout():
    if companion.available() or companion.state_path().exists():
        await companion.toggle(False)
    else:
        companion.credentials().sign_out()
    get_classroom_auth().sign_out()
    return {"authenticated": False}


@router.get("/courses")
async def classroom_courses():
    try:
        return {"courses": await list_classroom_courses(_signed_in_client())}
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e))


class SyncRequest(BaseModel):
    course_ids: list[str] | None = None


class FollowedRequest(BaseModel):
    course_ids: list[str]


@router.put("/followed")
async def classroom_followed(body: FollowedRequest):
    async with companion.sync_lock:
        return await _classroom_followed(body)


async def _classroom_followed(body: FollowedRequest):
    """Choose the courses to sync: this semester's, not every class ever joined."""
    try:
        courses = await _signed_in_client().courses()
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    known = {c.id for c in courses}
    unknown = [course_id for course_id in body.course_ids if course_id not in known]
    if unknown:
        raise HTTPException(
            status_code=400, detail=f"Not your active courses: {', '.join(unknown)}"
        )
    previous = set(followed_course_ids())
    followed = set_followed_courses(body.course_ids)
    claim_courses(courses)
    removed = [
        course.knowledge_base for course in unfollowed_courses() if course.course_id in previous
    ]
    study.wake.set()
    companion.wake.set()
    return {"followed": followed, "removed": removed, "errors": []}


async def _remove_course(course: CourseFolder) -> None:
    """Delete an unfollowed course's knowledge base and downloaded files.

    Selection is the scope everywhere: a course the learner does not follow
    must not be listed, searched or offered by any surface, so it cannot keep
    a knowledge base. Re-following it downloads and indexes it again.
    """
    from deeptutor.api.routers import knowledge as kb_routes

    if course.knowledge_base in kb_routes.get_kb_manager().list_knowledge_bases():
        await kb_routes.delete_knowledge_base_by_name(
            kb_routes.DeleteKnowledgeBaseRequest(name=course.knowledge_base)
        )
    folder = course.folder.resolve()
    if folder.is_relative_to(classroom_root().resolve()) and folder.is_dir():
        shutil.rmtree(folder)


async def _index_course(course: CourseFolder, background_tasks: BackgroundTasks) -> int:
    """Create the course's knowledge base, link its folder, queue new files.

    Goes through the knowledge routes so workspace scoping, ownership and the
    indexing progress shown in the Knowledge Center are exactly the UI's.
    """
    from deeptutor.api.routers import knowledge as kb_routes
    from deeptutor.services.rag.factory import DEFAULT_PROVIDER, has_ready_provider_index
    from deeptutor.services.rag.index_versioning import list_kb_versions

    name = course.knowledge_base
    manager = kb_routes.get_kb_manager()
    if name in manager.list_knowledge_bases():
        kb_dir = manager.get_knowledge_base_path(name)
        if list_kb_versions(kb_dir) and not has_ready_provider_index(kb_dir, DEFAULT_PROVIDER):
            # An interrupted first build leaves a version that refuses appends
            # until rebuilt. Background tasks run in order, so the folder sync
            # queued below follows the rebuild and skips what it indexed.
            await kb_routes.reindex_knowledge_base(
                name, background_tasks, indexing_llm="", config_fingerprint="", embedding_model=""
            )
    else:
        await kb_routes.create_knowledge_base(
            background_tasks,
            name=name,
            files=[],
            rag_provider=DEFAULT_PROVIDER,
            pageindex_mode="",
            search_mode="",
            rel_paths=None,
            indexing_llm="",
            embedding_model="",
            storage_workspace_id=None,
        )
    folder = course.folder.resolve()
    linked = next(
        (
            f
            for f in kb_routes.get_kb_manager().get_linked_folders(name)
            if Path(f["path"]) == folder
        ),
        None,
    )
    if linked is None:
        info = await kb_routes.link_folder(
            name, kb_routes.LinkFolderRequest(folder_path=str(folder))
        )
        linked = info.model_dump()
    result = await kb_routes.sync_folder(name, linked["id"], background_tasks)
    return result.file_count


@router.post("/sync")
async def classroom_sync(background_tasks: BackgroundTasks, body: SyncRequest | None = None):
    async with companion.sync_lock:
        return await _classroom_sync(background_tasks, body)


async def _classroom_sync(background_tasks: BackgroundTasks, body: SyncRequest | None = None):
    try:
        result = await sync_courses(_signed_in_client(), body.course_ids if body else None)
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    study.wake.set()
    errors = list(result.errors)
    indexing = 0
    for course in result.courses:
        try:
            indexing += await _index_course(course, background_tasks)
        except HTTPException as e:
            errors.append(f"{course.knowledge_base}: {e.detail}")
        except Exception as e:
            logger.exception("Indexing setup failed for %s", course.knowledge_base)
            errors.append(f"{course.knowledge_base}: {e}")
    return {
        "courses_synced": result.courses_synced,
        "files_downloaded": result.files_downloaded,
        "files_skipped": result.files_skipped,
        "files_sorted": result.files_sorted,
        "files_indexing": indexing,
        "knowledge_bases": [c.knowledge_base for c in result.courses],
        "errors": errors,
        "delivery_failed": len(result.errors) > len(result.warnings),
        "sync_warnings": bool(result.warnings),
        "indexing_failed": len(errors) > len(result.errors),
    }


def _course_status(knowledge_base: str) -> str:
    from deeptutor.api.routers import knowledge as kb_routes
    from deeptutor.services.rag.factory import DEFAULT_PROVIDER, has_ready_provider_index

    manager = kb_routes.get_kb_manager()
    if knowledge_base not in manager.list_knowledge_bases():
        return "not_synced"
    if has_ready_provider_index(manager.get_knowledge_base_path(knowledge_base), DEFAULT_PROVIDER):
        return "ready"
    entry = manager.get_kb_entry(knowledge_base) or {}
    return "indexing" if entry.get("status") == "processing" else "not_ready"


def _course_files(folder: Path, course_name: str = "") -> list[dict[str, Any]]:
    from deeptutor.services.classroom.organize import CATEGORIES, LABS, lab_category, lab_order

    # Keep existing sync identities, download URLs and index paths intact.
    groups: dict[str, list[dict[str, Any]]] = {key: [] for key in (*CATEGORIES, "Unsorted")}
    for category in (*CATEGORIES, None):
        base = folder / category if category else folder
        if not base.is_dir() or base.is_symlink():
            continue
        for f in base.rglob("*") if category else base.iterdir():
            if not f.is_file() or f.is_symlink():
                continue
            label = lab_category(f, course_name) or category or "Unsorted"
            groups[label].append(
                {"name": f.name, "path": f.relative_to(folder).as_posix(), "size": f.stat().st_size}
            )
    for label, files in groups.items():
        if label == LABS:
            files.sort(key=lambda f: lab_order(f["name"]))
        else:
            files.sort(key=lambda f: f["name"].casefold())
    return [{"category": k, "files": v} for k, v in groups.items() if v]


@router.get("/my-courses")
async def my_courses():
    """The learner's followed courses: the only courses Folio shows."""
    rows = []
    for course in followed_course_summaries():
        folder = followed_course(course["id"])
        groups = (
            _course_files(folder.folder, course["name"])
            if folder and folder.folder.is_dir()
            else []
        )
        rows.append(
            {
                **course,
                "status": _course_status(course["knowledge_base"]),
                "counts": {g["category"]: len(g["files"]) for g in groups},
            }
        )
    return {"courses": rows}


@router.get("/my-courses/{course_id}")
async def my_course(course_id: str):
    course = followed_course(course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="Not one of your courses")
    summary = next(c for c in followed_course_summaries() if c["id"] == course_id)
    return {
        **summary,
        "status": _course_status(course.knowledge_base),
        "groups": _course_files(course.folder, summary["name"]) if course.folder.is_dir() else [],
    }


@router.get("/my-courses/{course_id}/files/{file_path:path}")
async def my_course_file(course_id: str, file_path: str):
    course = followed_course(course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="Not one of your courses")
    folder = course.folder.resolve()
    target = (folder / file_path).resolve()
    if not target.is_relative_to(folder) or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target, filename=target.name, content_disposition_type="inline")
