"""Sync Google Classroom courses into per-course folders.

Each course gets its own folder under ``data/user/classroom``; new materials
are downloaded there. The API layer links each folder to a knowledge base of
the same name so Folio's folder sync indexes whatever arrived.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import logging
from pathlib import Path
import re
import shutil
import time
from typing import Any

from deeptutor.services.path_service import get_path_service

from .client import ClassroomClient, Course
from .oauth import classroom_private_root, read_private_json, write_private_json
from .organize import CourseFile, categorize, destination

logger = logging.getLogger(__name__)

_MAX_KB_NAME = 80
# Knowledge-base names may not contain these (deeptutor.knowledge.naming).
_RESERVED_IN_KB_NAME = re.compile(r'[<>:"/\\|?*#%\x00-\x1f\x7f]+')


@dataclass
class CourseFolder:
    course_id: str
    knowledge_base: str
    folder: Path


@dataclass
class SyncResult:
    courses_synced: int = 0
    files_downloaded: int = 0
    files_skipped: int = 0
    files_sorted: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    courses: list[CourseFolder] = field(default_factory=list)


def _describe(error: Exception) -> str:
    # Timeouts and some transport errors stringify to "", which hides the cause.
    return f"{type(error).__name__}: {error}" if str(error) else type(error).__name__


def classroom_root() -> Path:
    return get_path_service().get_user_root() / "classroom"


def _state_path() -> Path:
    return classroom_private_root() / "sync_state.json"


def _load_state() -> dict[str, Any]:
    state = read_private_json(_state_path()) or {}
    state.setdefault("synced_files", {})
    state.setdefault("courses", {})
    # Course ids the learner follows this semester; nothing syncs until chosen.
    state.setdefault("followed", [])
    return state


def followed_course_ids() -> list[str]:
    return list(_load_state()["followed"])


def set_followed_courses(course_ids: list[str]) -> list[str]:
    state = _load_state()
    state["followed"] = list(dict.fromkeys(course_ids))
    write_private_json(_state_path(), state)
    return state["followed"]


def _slug(name: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_\- ]", "", name).strip()[:60]
    return safe.replace(" ", "-").lower() or "course"


def _kb_name(name: str) -> str:
    clean = re.sub(r"\s{2,}", " ", _RESERVED_IN_KB_NAME.sub(" - ", name)).strip(" -")
    return clean[:_MAX_KB_NAME].strip() or "Course"


def _claim(course: Course, state: dict[str, Any]) -> CourseFolder:
    """The course's folder and knowledge-base name, unique across courses."""
    known = state["courses"].get(course.id)
    if known:
        known.update(name=course.name, section=course.section)
        known["knowledge_base"] = _kb_name(known["knowledge_base"])
        return CourseFolder(course.id, known["knowledge_base"], Path(known["folder"]))
    others = [c for cid, c in state["courses"].items() if cid != course.id]
    taken_folders = {c["folder"] for c in others}
    taken_names = {c["knowledge_base"].casefold() for c in others}
    folder = classroom_root() / _slug(course.name)
    if str(folder) in taken_folders:
        folder = folder.with_name(f"{folder.name}-{course.id[-6:]}")
    name = _kb_name(course.name)
    if name.casefold() in taken_names:
        name = _kb_name(f"{name} ({course.section or course.id[-6:]})")
    state["courses"][course.id] = {
        "name": course.name,
        "section": course.section,
        "folder": str(folder),
        "knowledge_base": name,
    }
    return CourseFolder(course.id, name, folder)


def recovered_state() -> dict[str, Any]:
    """Resolve an interrupted sort before sync or study inventory reads file identities."""
    state = _load_state()
    synced: dict[str, str] = state["synced_files"]
    # A crash between moving a file and saving its new path must not duplicate it.
    pending = state.pop("moving", None)
    if pending:
        target = Path(pending["target"])
        if (
            not Path(pending["source"]).exists()
            and target.is_file()
            and target.resolve().is_relative_to(classroom_root().resolve())
            and target.stat().st_ino == pending["inode"]
        ):
            for key, where in synced.items():
                if where == pending["source"]:
                    synced[key] = str(target)
        write_private_json(_state_path(), state)
    return state


async def sync_courses(client: ClassroomClient, course_ids: list[str] | None = None) -> SyncResult:
    """Download new materials of followed courses (or the given subset of them)."""
    result = SyncResult()
    state = recovered_state()
    synced = state["synced_files"]

    wanted = set(state["followed"])
    if course_ids:
        wanted &= set(course_ids)
    if not wanted:
        result.errors.append("Choose the courses you follow this semester first.")
        return result
    courses = [c for c in await client.courses() if c.id in wanted]

    for course in courses:
        claimed = _claim(course, state)
        claimed.folder.mkdir(parents=True, exist_ok=True)
        warnings_before = len(getattr(client, "warnings", []))
        try:
            attachments = await client.attachments(course.id)
        except Exception as e:
            logger.error("Failed to list attachments for %s: %s", course.name, _describe(e))
            result.errors.append(f"{course.name}: {_describe(e)}")
            continue

        inventory = state["courses"][course.id].setdefault("inventory", {})
        root = claimed.folder.resolve()
        if root == classroom_root().resolve() or not root.is_relative_to(
            classroom_root().resolve()
        ):
            raise ValueError("Invalid course directory")
        posts = state["courses"][course.id].setdefault("posts", {})
        partial = len(getattr(client, "warnings", [])) > warnings_before
        state["courses"][course.id]["partial_access"] = partial
        if not partial:
            posts.clear()
            for record in inventory.values():
                record["available"] = False
        for a in attachments:
            if a.post_id and (a.due_date or a.link_url):
                posts[a.id] = {
                    "title": a.title,
                    "due": a.due_date,
                    "url": a.link_url or a.post_url,
                    "post": a.post_id,
                }
        drive = {a.id: a for a in attachments if a.drive_file_id}
        check = [
            a.drive_file_id
            for k, a in drive.items()
            if time.time() - inventory.get(k, {}).get("checked", 0) > 21600
        ]
        revisions = await client.revisions(check) if check and hasattr(client, "revisions") else {}
        for file_id, att in drive.items():
            key = f"{course.id}:{file_id}"
            legacy = Path(synced.get(file_id, "")).resolve()
            if file_id in synced and legacy.is_relative_to(root):
                synced[key] = synced.pop(file_id)
            old = Path(synced.get(key, "")).resolve()
            exists = old.is_relative_to(root) and old.is_file()
            record = inventory.setdefault(file_id, {})
            version = revisions.get(att.drive_file_id)
            # On migration establish a baseline without downloading the whole semester again.
            changed = (version and record.get("version") and record["version"] != version) or (
                att.updated and record.get("updated") and record["updated"] != att.updated
            )
            record.update(
                post=att.post_id,
                title=att.post_title,
                url=att.post_url,
                published=att.post_date,
                available=True,
            )
            if exists and not changed:
                result.files_skipped += 1
            else:
                try:
                    downloaded = await client.download_file(att.drive_file_id, claimed.folder)
                    if exists:
                        with old.open("rb") as before, downloaded.open("rb") as after:
                            same = (
                                hashlib.file_digest(before, "sha256").digest()
                                == hashlib.file_digest(after, "sha256").digest()
                            )
                        if same:
                            downloaded.unlink()
                            downloaded = old
                            result.files_skipped += 1
                        else:
                            backup = (
                                classroom_private_root()
                                / "revisions"
                                / hashlib.sha256(key.encode()).hexdigest()
                            )
                            backup.mkdir(parents=True, exist_ok=True)

                            shutil.copy2(old, backup / f"{time.time_ns()}{old.suffix}")
                            downloaded.replace(old)
                            downloaded = old
                            result.files_downloaded += 1
                    else:
                        result.files_downloaded += 1
                except Exception as e:
                    result.errors.append(f"{course.name} / {att.title}: {_describe(e)}")
                    continue
                synced[key] = str(downloaded)
                record["updated"] = att.updated
            if version:
                record.update(version=version, checked=time.time())
            record["updated"] = att.updated
            record["key"] = key
            if not exists or changed:
                write_private_json(_state_path(), state)

        # Anything still loose in the course folder (new, or from before sorting
        # existed) is filed under a category in one model call per course.
        # A file whose post was since edited or removed on Classroom is still
        # sorted, just from its name alone.
        root = claimed.folder.resolve()
        context = {f"{course.id}:{att.id}": att for att in attachments}
        by_path: dict[Path, CourseFile] = {}
        for att_id, where in synced.items():
            path = Path(where).resolve()
            if path.parent != root or not path.is_file() or path in by_path:
                continue
            att = context.get(att_id)
            by_path[path] = (
                CourseFile(path, att.title, att.post_title, att.source, att.due_date)
                if att
                else CourseFile(path, path.stem)
            )
        loose = list(by_path.items())
        if loose:
            items = [item for _, item in loose]
            for (path, _), category in zip(loose, await categorize(items, course.name)):
                target = destination(claimed.folder, category, path)
                state["moving"] = dict(
                    source=str(path), target=str(target), inode=path.stat().st_ino
                )
                write_private_json(_state_path(), state)
                path.rename(target)
                moved = str(target)
                state.pop("moving")
                for other, where in list(synced.items()):
                    if Path(where).resolve() == path:
                        synced[other] = moved
            result.files_sorted += len(loose)
            write_private_json(_state_path(), state)

        result.courses_synced += 1
        result.courses.append(claimed)

    result.warnings = list(dict.fromkeys(getattr(client, "warnings", [])))
    result.errors.extend(result.warnings)
    write_private_json(_state_path(), state)
    return result


async def list_classroom_courses(client: ClassroomClient) -> list[dict[str, Any]]:
    """Return courses for the UI picker, marking the ones being followed."""
    followed = set(_load_state()["followed"])
    courses = await client.courses()
    return [
        {"id": c.id, "name": c.name, "section": c.section, "followed": c.id in followed}
        for c in courses
    ]


def synced_courses() -> list[dict[str, str]]:
    """Followed courses synced so far, each with the knowledge base of its files."""
    state = _load_state()
    followed = set(state["followed"])
    return [
        {
            "name": str(course.get("name") or course.get("knowledge_base") or ""),
            "section": str(course.get("section") or ""),
            "knowledge_base": str(course["knowledge_base"]),
        }
        for course_id, course in state["courses"].items()
        if course.get("knowledge_base") and course_id in followed
    ]


def unfollowed_courses() -> list[CourseFolder]:
    """Courses synced earlier that the learner no longer follows."""
    state = _load_state()
    followed = set(state["followed"])
    return [
        CourseFolder(course_id, course["knowledge_base"], Path(course["folder"]))
        for course_id, course in state["courses"].items()
        if course_id not in followed and course.get("knowledge_base")
    ]


def forget_course(course_id: str) -> None:
    """Drop a course and the records of its downloaded files."""
    state = _load_state()
    course = state["courses"].pop(course_id, None)
    if course:
        folder = Path(course["folder"]).resolve()
        state["synced_files"] = {
            att_id: path
            for att_id, path in state["synced_files"].items()
            if not Path(path).resolve().is_relative_to(folder)
        }
    write_private_json(_state_path(), state)


def claim_courses(courses: list[Course]) -> None:
    """Give followed courses their folder and knowledge-base name right away."""
    state = _load_state()
    followed = set(state["followed"])
    for course in courses:
        if course.id in followed:
            _claim(course, state)
    write_private_json(_state_path(), state)


def followed_course(course_id: str) -> CourseFolder | None:
    state = _load_state()
    course = state["courses"].get(course_id)
    if course_id not in state["followed"] or not course:
        return None
    return CourseFolder(course_id, course["knowledge_base"], Path(course["folder"]))


def followed_course_summaries() -> list[dict[str, Any]]:
    """Followed courses in the learner's order, for the Courses page."""
    state = _load_state()
    rows = []
    for course_id in state["followed"]:
        course = state["courses"].get(course_id)
        if not course:
            continue
        rows.append(
            {
                "id": course_id,
                "partial_access": bool(course.get("partial_access")),
                "name": course.get("name") or course["knowledge_base"],
                "section": course.get("section") or "",
                "knowledge_base": course["knowledge_base"],
            }
        )
    return rows
