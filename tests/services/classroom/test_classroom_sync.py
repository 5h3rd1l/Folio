from __future__ import annotations

from pathlib import Path

import pytest

from deeptutor.services.classroom import organize, sync
from deeptutor.services.classroom.client import Attachment, Course
from deeptutor.services.classroom.organize import CourseFile, guess_category


class _FakeClient:
    def __init__(self, attachments: list[Attachment]) -> None:
        self._attachments = attachments
        self.downloads = 0

    async def courses(self) -> list[Course]:
        return [Course(id="os", name="Operating System"), Course(id="old", name="Last Year")]

    async def attachments(self, course_id: str) -> list[Attachment]:
        return [a for a in self._attachments if a.course_id == course_id]

    async def download_file(self, file_id: str, dest: Path) -> Path:
        self.downloads += 1
        dest.mkdir(parents=True, exist_ok=True)
        name = {"d1": "ch1.pptx", "d2": "Q1.docx", "d3": "outline.pdf"}[file_id]
        path = dest / name
        path.write_text(file_id)
        return path


def _att(att_id: str, course: str, post: str, source: str = "materials") -> Attachment:
    return Attachment(
        id=att_id,
        title=att_id,
        course_id=course,
        source=source,
        drive_file_id=att_id,
        post_title=post,
    )


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(sync, "_state_path", lambda: tmp_path / "state.json")
    monkeypatch.setattr(sync, "classroom_root", lambda: tmp_path / "classroom")

    async def by_post(items: list[CourseFile], course_name: str) -> list[str]:
        return [guess_category(item) for item in items]

    monkeypatch.setattr(sync, "categorize", by_post)
    return tmp_path


@pytest.mark.asyncio
async def test_nothing_syncs_until_courses_are_chosen(isolated: Path) -> None:
    client = _FakeClient([_att("d1", "os", "lecture 1")])

    result = await sync.sync_courses(client)

    assert result.courses_synced == 0
    assert client.downloads == 0
    assert result.errors == ["Choose the courses you follow this semester first."]


@pytest.mark.asyncio
async def test_only_followed_courses_sync_and_files_are_sorted(isolated: Path) -> None:
    client = _FakeClient(
        [
            _att("d1", "os", "lecture 1"),
            _att("d2", "os", "Quiz 1", source="coursework"),
            _att("d3", "os", "Course outline"),
            _att("d1", "old", "lecture 1"),
        ]
    )
    sync.set_followed_courses(["os"])

    result = await sync.sync_courses(client)

    folder = isolated / "classroom" / "operating-system"
    assert result.courses_synced == 1
    assert result.files_sorted == 3
    assert (folder / organize.SLIDES / "ch1.pptx").is_file()
    assert (folder / organize.ASSESSMENTS / "Q1.docx").is_file()
    assert (folder / organize.SCHEME / "outline.pdf").is_file()
    assert not any(p.is_file() for p in folder.iterdir())

    again = await sync.sync_courses(client)
    assert again.files_sorted == 0
    assert again.files_skipped == 3


@pytest.mark.asyncio
async def test_records_sharing_one_file_move_it_once(isolated: Path) -> None:
    client = _FakeClient([_att("d1", "os", "lecture 1"), _att("dup", "os", "lecture 1 again")])
    sync.set_followed_courses(["os"])
    folder = isolated / "classroom" / "operating-system"
    folder.mkdir(parents=True)
    shared = folder / "ch1.pptx"
    shared.write_text("x")
    state = sync._load_state()
    state["synced_files"] = {"d1": str(shared), "dup": str(shared)}
    sync.write_private_json(sync._state_path(), state)

    result = await sync.sync_courses(client)

    moved = folder / organize.SLIDES / "ch1.pptx"
    assert result.files_sorted == 1
    assert moved.is_file()
    assert set(sync._load_state()["synced_files"].values()) == {str(moved)}


@pytest.mark.parametrize(
    ("post", "name", "source", "expected"),
    [
        ("Course outline, CLOs", "MA105.pdf", "materials", organize.SCHEME),
        ("Assignment 2", "A2.pdf", "coursework", organize.ASSESSMENTS),
        ("Reference books", "Calculus 10th edition.pdf", "materials", organize.BOOKS),
        ("lecture 7", "ch7.pptx", "materials", organize.SLIDES),
        ("", "selection-form.pdf", "announcements", organize.EXTRAS),
    ],
)
def test_keyword_fallback(post: str, name: str, source: str, expected: str, tmp_path: Path) -> None:
    item = CourseFile(tmp_path / name, title=name, post_title=post, source=source)
    assert guess_category(item) == expected


def _state_with_two_courses(root: Path) -> tuple[Path, Path]:
    kept, dropped = root / "classroom" / "os", root / "classroom" / "old"
    for folder in (kept, dropped):
        (folder / organize.SLIDES).mkdir(parents=True)
        (folder / organize.SLIDES / "f.pdf").write_text("x")
    state = sync._load_state()
    state["courses"] = {
        "os": {"name": "OS", "folder": str(kept), "knowledge_base": "OS"},
        "old": {"name": "Old", "folder": str(dropped), "knowledge_base": "Old"},
    }
    state["synced_files"] = {
        "a": str(kept / organize.SLIDES / "f.pdf"),
        "b": str(dropped / organize.SLIDES / "f.pdf"),
    }
    state["followed"] = ["os"]
    sync.write_private_json(sync._state_path(), state)
    return kept, dropped


def test_unfollowed_course_is_listed_then_forgotten(isolated: Path) -> None:
    kept, _ = _state_with_two_courses(isolated)

    assert [c.course_id for c in sync.unfollowed_courses()] == ["old"]
    sync.forget_course("old")

    state = sync._load_state()
    assert list(state["courses"]) == ["os"]
    assert state["synced_files"] == {"a": str(kept / organize.SLIDES / "f.pdf")}


@pytest.mark.asyncio
async def test_removing_a_course_deletes_its_knowledge_base_and_files(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.api.routers import classroom as routes
    from deeptutor.api.routers import knowledge as kb_routes

    _, dropped = _state_with_two_courses(isolated)
    deleted: list[str] = []

    class _Manager:
        def list_knowledge_bases(self) -> list[str]:
            return ["OS", "Old", "My own notes"]

    async def delete(payload):
        deleted.append(payload.name)

    monkeypatch.setattr(kb_routes, "get_kb_manager", lambda: _Manager())
    monkeypatch.setattr(kb_routes, "delete_knowledge_base_by_name", delete)
    monkeypatch.setattr(routes, "classroom_root", lambda: isolated / "classroom")

    await routes._remove_course(sync.unfollowed_courses()[0])

    assert deleted == ["Old"]
    assert not dropped.exists()


@pytest.mark.asyncio
async def test_removal_never_touches_folders_outside_classroom(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.api.routers import classroom as routes
    from deeptutor.api.routers import knowledge as kb_routes

    outside = isolated / "somewhere-else"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")

    class _Manager:
        def list_knowledge_bases(self) -> list[str]:
            return []

    monkeypatch.setattr(kb_routes, "get_kb_manager", lambda: _Manager())
    monkeypatch.setattr(routes, "classroom_root", lambda: isolated / "classroom")

    await routes._remove_course(sync.CourseFolder("x", "X", outside))

    assert (outside / "keep.txt").is_file()


@pytest.mark.asyncio
async def test_course_file_route_serves_only_inside_a_followed_course(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi import HTTPException
    from fastapi.responses import FileResponse

    from deeptutor.api.routers import classroom as routes

    kept, _ = _state_with_two_courses(isolated)
    (isolated / "secret.txt").write_text("no")

    response = await routes.my_course_file("os", f"{organize.SLIDES}/f.pdf")
    assert isinstance(response, FileResponse)
    assert Path(response.path) == (kept / organize.SLIDES / "f.pdf").resolve()

    for course_id, path in [("os", "../../secret.txt"), ("old", f"{organize.SLIDES}/f.pdf")]:
        with pytest.raises(HTTPException) as caught:
            await routes.my_course_file(course_id, path)
        assert caught.value.status_code == 404


@pytest.mark.asyncio
async def test_course_detail_groups_files_by_folder(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.api.routers import classroom as routes

    kept, _ = _state_with_two_courses(isolated)
    (kept / "loose.docx").write_text("x")
    monkeypatch.setattr(routes, "_course_status", lambda name: "ready")

    detail = await routes.my_course("os")

    assert detail["name"] == "OS"
    assert [g["category"] for g in detail["groups"]] == [organize.SLIDES, "Unsorted"]
    assert detail["groups"][0]["files"][0]["path"] == f"{organize.SLIDES}/f.pdf"
    assert (await routes.my_courses())["courses"][0]["counts"] == {
        organize.SLIDES: 1,
        "Unsorted": 1,
    }


@pytest.mark.asyncio
async def test_file_whose_post_was_removed_is_still_sorted(isolated: Path) -> None:
    client = _FakeClient([])
    sync.set_followed_courses(["os"])
    folder = isolated / "classroom" / "operating-system"
    folder.mkdir(parents=True)
    orphan = folder / "Week 9 notes.pdf"
    orphan.write_text("x")
    state = sync._load_state()
    state["synced_files"] = {"gone": str(orphan)}
    sync.write_private_json(sync._state_path(), state)

    result = await sync.sync_courses(client)

    assert result.files_sorted == 1
    assert (folder / organize.SLIDES / "Week 9 notes.pdf").is_file()


@pytest.mark.asyncio
async def test_recover_interrupted_sort(isolated, monkeypatch):
    client = _FakeClient([_att("d1", "os", "lecture 1")])
    sync.set_followed_courses(["os"])
    rename = Path.rename

    def interrupt(path, target):
        rename(path, target)
        raise InterruptedError()

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", interrupt)
        with pytest.raises(InterruptedError):
            await sync.sync_courses(client)
    assert sync._load_state()["moving"]
    result = await sync.sync_courses(client)
    assert result.files_skipped == 1 and client.downloads == 1
    state = sync._load_state()
    assert "moving" not in state
    assert Path(state["synced_files"]["os:d1"]).is_file()


@pytest.mark.asyncio
async def test_partial_access_is_scoped_to_course(isolated):
    class Client(_FakeClient):
        warnings = []

        async def attachments(self, course_id):
            if course_id == "os":
                self.warnings.append("materials unavailable")
                return []
            return await super().attachments(course_id)

    sync.set_followed_courses(["os", "old"])
    await sync.sync_courses(
        _FakeClient([_att("d1", "os", "Lecture 1"), _att("d2", "old", "Lecture 2")])
    )
    result = await sync.sync_courses(Client([]))
    courses = sync._load_state()["courses"]
    assert result.warnings
    assert courses["os"]["inventory"]["d1"]["available"]
    assert not courses["old"]["inventory"]["d2"]["available"]
    assert all(Path(path).is_file() for path in sync._load_state()["synced_files"].values())
    assert courses["os"]["partial_access"]
    assert not courses["old"]["partial_access"]
    await sync.sync_courses(_FakeClient([]))
    assert not sync._load_state()["courses"]["os"]["partial_access"]


@pytest.mark.asyncio
async def test_lab_manuals_keep_old_links_and_match_card_counts(isolated, monkeypatch):
    from deeptutor.api.routers import classroom as routes

    kept, _ = _state_with_two_courses(isolated)
    monkeypatch.setattr(routes, "_course_status", lambda name: "ready")
    old = kept / organize.ASSESSMENTS
    old.mkdir()
    for name in ("Lab Manual 10.pdf", "Lab_02.docx", "Lab Quiz 1.pdf", "Lab 3 Assignment.pdf"):
        (old / name).write_text("x")
    new = kept / organize.LABS
    new.mkdir()
    (new / "CY433L_Lab_06_Example.pdf").write_text("x")
    groups = (await routes.my_course("os"))["groups"]
    assert groups[0]["category"] == organize.LABS
    assert [f["name"] for f in groups[0]["files"]] == [
        "Lab_02.docx",
        "CY433L_Lab_06_Example.pdf",
        "Lab Manual 10.pdf",
    ]
    file = await routes.my_course_file("os", groups[0]["files"][0]["path"])
    assert Path(file.path) == old / "Lab_02.docx"
    counts = (await routes.my_courses())["courses"][0]["counts"]
    assert counts[organize.LABS] == 3 and counts[organize.ASSESSMENTS] == 2


@pytest.mark.asyncio
async def test_lab_handouts_override_coursework_sort(monkeypatch):
    async def graded(items, course):
        return {i: organize.ASSESSMENTS for i in range(1, len(items) + 1)}

    monkeypatch.setattr(organize, "_ask_model", graded)
    items = [
        CourseFile(Path(name), source="coursework")
        for name in (
            "Lab Manual_05.pdf",
            "LAB 06.docx",
            "DFReportTemplate.docx",
            "Forensics_Artifact_Activities2.docx",
            "Quiz 1.docx",
            "PDC Lab 14 Nov.mp4",
        )
    ]
    assert await organize.categorize(items, "DF LAB VA") == [
        organize.LABS,
        organize.LABS,
        organize.LAB_RESOURCES,
        organize.LAB_RESOURCES,
        organize.ASSESSMENTS,
        organize.ASSESSMENTS,
    ]
