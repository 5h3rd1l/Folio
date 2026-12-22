"""Google Classroom API client — courses, materials, and file downloads."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

import httpx

from .oauth import ClassroomAuth

logger = logging.getLogger(__name__)

_API = "https://classroom.googleapis.com/v1"
_DRIVE_API = "https://www.googleapis.com/drive/v3"


@dataclass
class Course:
    id: str
    name: str
    section: str = ""
    state: str = "ACTIVE"


@dataclass
class Attachment:
    id: str
    title: str
    course_id: str
    source: str  # "materials" | "coursework" | "announcements"
    drive_file_id: str | None = None
    link_url: str | None = None
    mime_type: str = ""
    post_title: str = ""
    post_date: str = ""
    due_date: str = ""
    post_id: str = ""
    updated: str = ""
    post_url: str = ""


class ClassroomClient:
    """Fetches courses, materials, and downloads files from Google Classroom."""

    def __init__(self, auth: ClassroomAuth) -> None:
        self.warnings: list[str] = []
        self._auth = auth

    @property
    def is_authenticated(self) -> bool:
        return self._auth.is_authenticated

    async def _headers(self) -> dict[str, str]:
        token = await self._auth.get_access_token()
        return {"Authorization": f"Bearer {token}"}

    async def _get(self, url: str, params: dict | None = None) -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=await self._headers(), params=params)
            if resp.status_code == 401:
                raise PermissionError("Google token expired or revoked")
            resp.raise_for_status()
            return resp.json()

    async def courses(self) -> list[Course]:
        """List active courses the user is enrolled in."""
        results: list[Course] = []
        page_token = None
        while True:
            params: dict[str, Any] = {
                "courseStates": "ACTIVE",
                "pageSize": 100,
            }
            if page_token:
                params["pageToken"] = page_token
            data = await self._get(f"{_API}/courses", params)
            for c in data.get("courses", []):
                results.append(
                    Course(
                        id=c["id"],
                        name=c.get("name", "Untitled"),
                        section=c.get("section", ""),
                        state=c.get("courseState", "ACTIVE"),
                    )
                )
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return results

    async def attachments(self, course_id: str) -> list[Attachment]:
        """List all file attachments from materials, coursework, and announcements."""
        results: list[Attachment] = []

        for source, endpoint in [
            ("materials", f"{_API}/courses/{course_id}/courseWorkMaterials"),
            ("coursework", f"{_API}/courses/{course_id}/courseWork"),
            ("announcements", f"{_API}/courses/{course_id}/announcements"),
        ]:
            page_token = None
            while True:
                params: dict[str, Any] = {"pageSize": 50}
                if page_token:
                    params["pageToken"] = page_token
                try:
                    data = await self._get(endpoint, params)
                except httpx.HTTPStatusError as e:
                    if e.response.status_code in (403, 404):
                        self.warnings.append(
                            f"{course_id}: {source} unavailable ({e.response.status_code})"
                        )
                        break
                    raise

                items = data.get(
                    "courseWorkMaterial", data.get("courseWork", data.get("announcements", []))
                )
                for item in items:
                    post_title = item.get("title", "")
                    post_date = item.get("creationTime", "")
                    due = item.get("dueDate", {})
                    due_str = ""
                    if due and "year" in due:
                        due_str = f"{due['year']}-{due.get('month', 1):02d}-{due.get('day', 1):02d}"

                    if due_str:
                        results.append(
                            Attachment(
                                id="due:" + item["id"],
                                title=post_title,
                                course_id=course_id,
                                source=source,
                                post_id=item["id"],
                                due_date=due_str,
                                post_url=item.get("alternateLink", ""),
                            )
                        )
                    for mat in item.get("materials", []):
                        drive = mat.get("driveFile", {}).get("driveFile", {})
                        link = mat.get("link", {})
                        if drive.get("id"):
                            results.append(
                                Attachment(
                                    id=drive["id"],
                                    title=drive.get("title", "Untitled"),
                                    course_id=course_id,
                                    source=source,
                                    drive_file_id=drive["id"],
                                    mime_type=drive.get("mimeType", ""),
                                    post_title=post_title,
                                    post_date=post_date,
                                    post_id=item.get("id", ""),
                                    updated=item.get("updateTime", ""),
                                    post_url=item.get("alternateLink", ""),
                                    due_date=due_str,
                                )
                            )
                        elif link.get("url"):
                            results.append(
                                Attachment(
                                    id=link["url"],
                                    title=link.get("title", link["url"]),
                                    course_id=course_id,
                                    source=source,
                                    link_url=link["url"],
                                    post_title=post_title,
                                    post_date=post_date,
                                    post_id=item.get("id", ""),
                                    updated=item.get("updateTime", ""),
                                    post_url=item.get("alternateLink", ""),
                                    due_date=due_str,
                                )
                            )

                page_token = data.get("nextPageToken")
                if not page_token:
                    break
        return results

    async def revisions(self, ids: list[str]) -> dict[str, str]:
        # Keep metadata requests scoped to attached files. Avoid an account-wide Drive listing.
        import asyncio

        changes = {}
        headers = await self._headers()
        async with httpx.AsyncClient(timeout=25) as http:

            async def fetch(key):
                try:
                    response = await http.get(
                        f"{_DRIVE_API}/files/{key}",
                        headers=headers,
                        params={"fields": "modifiedTime", "supportsAllDrives": "true"},
                    )
                    response.raise_for_status()
                    changes[key] = response.json()["modifiedTime"]
                except (httpx.HTTPError, KeyError, ValueError):
                    self.warnings.append(
                        "Could not check a Drive revision. Check file permissions."
                    )

            for start in range(0, len(ids), 5):
                await asyncio.gather(*(fetch(k) for k in ids[start : start + 5]))
        return changes

    async def download_file(self, file_id: str, dest: Path) -> Path:
        """Download a Drive file. Exports Google Docs/Slides/Sheets as PDF."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        headers = await self._headers()
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
            meta = await client.get(
                f"{_DRIVE_API}/files/{file_id}",
                headers=headers,
                params={"fields": "mimeType,name", "supportsAllDrives": "true"},
            )
            meta.raise_for_status()
            info = meta.json()
            mime = info.get("mimeType", "")

            google_types = {
                "application/vnd.google-apps.document": "application/pdf",
                "application/vnd.google-apps.presentation": "application/pdf",
                "application/vnd.google-apps.spreadsheet": "application/pdf",
            }
            if mime in google_types:
                export_mime = google_types[mime]
                resp = await client.get(
                    f"{_DRIVE_API}/files/{file_id}/export",
                    headers=headers,
                    params={"mimeType": export_mime},
                )
            else:
                resp = await client.get(
                    f"{_DRIVE_API}/files/{file_id}",
                    headers=headers,
                    params={"alt": "media", "supportsAllDrives": "true"},
                )
            resp.raise_for_status()

            out = _unused_path(dest / _safe_filename(info.get("name", file_id), mime))
            from deeptutor.services.file_io import atomic_write_bytes

            if not resp.content or (
                out.suffix.lower() == ".pdf" and b"%PDF-" not in resp.content[:1024]
            ):
                raise ValueError("Empty or invalid file")
            atomic_write_bytes(out, resp.content)
            if out.suffix.lower() == ".pdf":
                from .study import readable_pdf

                if not readable_pdf(out):
                    out.unlink(missing_ok=True)
                    raise ValueError("Downloaded PDF could not be opened. Original preserved.")
            return out


def _unused_path(path: Path) -> Path:
    """Another attachment may share the filename; never overwrite it."""
    candidate, n = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def _safe_filename(name: str, mime: str) -> str:
    """Sanitize a filename, adding .pdf extension for exported Google docs."""
    import re

    clean = re.sub(r'[<>:"/\\|?*]', "_", name).strip()
    if not clean:
        clean = "untitled"
    google_mimes = {
        "application/vnd.google-apps.document",
        "application/vnd.google-apps.presentation",
        "application/vnd.google-apps.spreadsheet",
    }
    if mime in google_mimes and not clean.lower().endswith(".pdf"):
        clean += ".pdf"
    return clean
