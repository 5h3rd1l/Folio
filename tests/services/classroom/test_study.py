from datetime import date, datetime
import json
from unittest.mock import AsyncMock

import pytest

from deeptutor.api.routers import study as api
from deeptutor.services.calendar.store import CalendarStore
from deeptutor.services.classroom import planning as p
from deeptutor.services.classroom import study as s
from deeptutor.services.classroom import sync
from deeptutor.services.classroom.client import Attachment, Course


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "classroom_root", lambda: tmp_path / "classroom")
    monkeypatch.setattr(sync, "_state_path", lambda: tmp_path / "state.json")
    monkeypatch.setattr(sync, "classroom_private_root", lambda: tmp_path / "private")
    monkeypatch.setattr(p, "get_calendar_store", lambda: CalendarStore(tmp_path / "cal.sqlite"))
    monkeypatch.setattr(s, "models", lambda: [dict(profile_id="fixture", model_id="test")])
    monkeypatch.setattr("shutil.which", lambda *_: None)
    sync.set_followed_courses(["ai"])
    sync.claim_courses([Course(id="ai", name="AI")])
    folder = sync.followed_course("ai").folder / "Lecture Slides"
    folder.mkdir(parents=True)
    (folder / "Lecture 1.txt").write_text("A queue is first in first out")
    s.inventory()
    return folder


def approval(evidence, count=1):
    return json.dumps(
        dict(claims_supported=True, evidence=evidence, questions_valid=[True] * count)
    )


async def configure(daily=2):
    await api.update_settings(
        api.Settings(
            preferences=s.Preferences(
                automatic=True, daily=daily, profile_id="fixture", model_id="test"
            ),
            profile="Use examples.",
        )
    )


@pytest.mark.asyncio
async def test_new_lecture_reader_practice_and_memory(setup, monkeypatch):
    await configure()
    assert not await s.prepare_one()
    (setup / "Lecture 2.txt").write_text("Breadth first search uses a queue")
    s.inventory()
    s.inventory()
    lesson = dict(
        notes="Start with a queue at the bank. Each customer waits for the people who got there earlier. [p. 1]",
        question="Why use a queue?",
        concepts=["Queue"],
    )
    complete = AsyncMock(return_value=json.dumps(lesson))
    monkeypatch.setattr(s, "complete", complete)
    assert await s.prepare_one()
    complete.return_value = approval({"1": "Breadth first search"})
    assert await s.prepare_one()
    assert not await s.prepare_one()
    assert complete.await_count == 2
    lid = api.today()["plan"][0]["id"]
    row = api.reader(lid)
    assert row["ready"] and row["notes"] == lesson["notes"] and not row["finished"]
    await api.activity(lid, api.Activity(position=0.42))
    assert api.reader(lid)["position"] == 0.42
    await api.edit(lid, api.Document(body="My own note", revision=row["revision"]))
    with pytest.raises(ValueError):
        await api.edit(lid, api.Document(body="Overwrite", revision=row["revision"]))
    await api.activity(lid, api.Activity(position=1, finish=True))
    complete.return_value = json.dumps(
        dict(result="partial", feedback="Think about ordering. [p. 1]")
    )
    await api.discuss(lid, api.Turn(message="It stores nodes", mode="attempt"))
    row = api.reader(lid)
    assert row["due"] > 0 and row["finished"]
    assert "partial" in api.course("ai")["memory"]
    assert s.note_path(row, "Discussion.md").exists()
    assert s.note_path(row).read_text() == "My own note"
    (setup / "Lecture 3.txt").write_text("Another queue")
    s.inventory()
    assert not await s.prepare_one()
    assert api.settings()["used"] == 2


@pytest.mark.asyncio
async def test_invalid_source_does_not_publish(setup, monkeypatch):
    await configure()
    lid = api.today()["plan"][0]["id"]
    await api.prepare(lid)
    monkeypatch.setattr(
        s,
        "complete",
        AsyncMock(
            return_value=json.dumps(
                dict(notes="x" * 100 + " [p. 4]", question="How does it work?", concepts=["Q"])
            )
        ),
    )
    assert await s.prepare_one()
    assert api.reader(lid)["state"] == "failed"
    assert not api.reader(lid)["ready"]


def test_datesheet_correction_and_replay(setup):
    exam = p.AcademicDate(
        title="AI Mid", day=date(2027, 2, 1), through=date(2027, 2, 7), tentative=True, course="ai"
    )
    start = date(2027, 1, 30)
    first = p.apply_dates([exam], p.agenda(start)["revision"], ["ai"])
    assert not p.apply_dates([exam], first["revision"], ["ai"])["changed"]
    assert p.agenda(start)["items"][0]["tentative"]
    exam.id = first["changed"][0]
    exam.tentative = False
    exam.clock = "09:00"
    exam.day = date(2027, 2, 3)
    p.apply_dates([exam], first["revision"], ["ai"])
    assert len(p.agenda(start)["items"]) == 1
    assert p.agenda(start)["items"][0]["clock"] == "09:00"
    with pytest.raises(ValueError):
        p.apply_dates([exam], first["revision"], ["ai"])


@pytest.mark.asyncio
async def test_shared_and_updated_drive(setup, monkeypatch):
    class Client:
        version = "one"

        async def courses(self):
            return [Course(id="ai", name="AI"), Course(id="pdc", name="PDC")]

        async def attachments(self, cid):
            return [
                Attachment(
                    id="drive",
                    drive_file_id="drive",
                    course_id=cid,
                    title="Lecture 02",
                    source="materials",
                )
            ]

        async def revisions(self, ids):
            return {"drive": self.version}

        async def download_file(self, key, dest):
            out = dest / "Lecture 02.txt"
            out.write_text(self.version)
            return out

    monkeypatch.setattr(sync, "categorize", AsyncMock(return_value=["Lecture Slides"]))
    sync.set_followed_courses(["ai", "pdc"])
    client = Client()
    assert (await sync.sync_courses(client)).files_downloaded == 2
    assert (await sync.sync_courses(client)).files_skipped == 2
    client.version = "two"
    state = sync._load_state()
    for course in state["courses"].values():
        course["inventory"]["drive"]["checked"] = 0
    sync.write_private_json(sync._state_path(), state)
    assert (await sync.sync_courses(client)).files_downloaded == 2
    assert (setup / "Lecture 02.txt").read_text() == "two"
    sync.set_followed_courses(["pdc"])
    s.inventory()
    assert (setup / "Lecture 02.txt").exists()
    assert all(c["id"] == "pdc" for c in api.today()["courses"])


def test_undo_calendar_batch_and_budget(setup):
    exam = p.AcademicDate(title="AI quiz", course="ai", day=date(2027, 1, 7))
    start = date(2027, 1, 3)
    revision = p.agenda(start)["revision"]
    save = p.apply_dates([exam], revision, ["ai"])
    items = p.agenda(start)["items"]
    assert len(items) == 1
    snapshot = api.today()
    schedule = p.forecast(
        snapshot["courses"], items, 10, s.Preferences(), datetime(2027, 1, 3, tzinfo=s.ZONE)
    )
    assert schedule[0]["tasks"][0]["minutes"] == 10
    assert schedule[0]["tasks"][0]["partial"]
    assert schedule[1]["tasks"][0]["minutes"] == 5
    assert not schedule[2]["tasks"]
    assert not api.today()["courses"][0]["lectures"][0]["finished"]
    p.undo_dates(save["revision"])
    assert not p.agenda(start)["items"]


@pytest.mark.asyncio
async def test_backfill_pause_and_archive(setup, monkeypatch):
    await configure()
    lid = api.today()["plan"][0]["id"]
    assert (await api.backfill("ai", api.Backfill(ids=[lid, lid])))["queued"] == 1
    assert (await api.backfill("ai", api.Backfill(ids=[lid])))["queued"] == 0
    prefs = api.settings()["preferences"]
    prefs.paused = True
    await api.update_settings(api.Settings(preferences=prefs, profile=""))
    assert not await s.prepare_one()
    assert api.reader(lid)["state"] == "queued"
    from deeptutor.api.routers import classroom

    client = AsyncMock()
    client.courses.return_value = [Course(id="ai", name="AI")]
    monkeypatch.setattr(classroom, "_signed_in_client", lambda: client)
    await classroom.classroom_followed(classroom.FollowedRequest(course_ids=[]))
    assert (setup / "Lecture 1.txt").is_file()
    with pytest.raises(ValueError):
        api.reader(lid)


def test_missing_or_invalid_lecture_is_actionable(setup):
    (setup / "Unreadable.pdf").write_bytes(b"%PDF-1.5\ninvalid")
    s.inventory()
    row = next(lesson for lesson in api.course("ai")["lectures"] if lesson["title"] == "Unreadable")
    assert row["state"] == "failed" and "PDF" in row["error"]


@pytest.mark.asyncio
async def test_independent_concept_reviews(setup, monkeypatch):
    await configure()
    (setup / "Lecture 2.txt").write_text("BFS uses a FIFO queue")
    s.inventory()
    checks = [dict(concept=c, question=f"Why use {c}?") for c in ["Queue", "BFS"]]
    model = AsyncMock(
        return_value=json.dumps(
            dict(
                notes="A bank line. " * 10 + " [p. 1]",
                concepts=["Queue", "BFS"],
                checks=checks,
                question="How does this work?",
            )
        )
    )
    monkeypatch.setattr(s, "complete", model)
    await s.prepare_one()
    model.return_value = approval({"1": "BFS uses a FIFO queue"}, 3)
    assert await s.prepare_one()
    lid = api.today()["plan"][0]["id"]
    with pytest.raises(ValueError):
        await api.discuss(
            lid, api.Turn(message="guess", mode="attempt", concept="Queue", question="Wrong")
        )
    assert model.await_count == 2
    for i, result in enumerate(["partial", "correct"]):
        model.return_value = json.dumps(dict(result=result, feedback="Check the order [p. 1]"))
        await api.discuss(lid, api.Turn(message="FIFO", mode="attempt", **checks[i]))
        row = api.reader(lid)
        assert row["checks"][i]["result"] == result
        assert row["checks"][0]["result"] == "partial"
        assert row["due"] == min(c["due"] for c in row["checks"] if c["attempts"])
        if not i:
            assert not row["checks"][1]["attempts"]
    assert "Queue — partial" in s.safe(s.course_dir("ai"), "CONCEPTS.md").read_text()
    with s.db() as db:
        cards = s.practice(s.lecture(db, lid))
        cards[0]["due"] = 1
        db.execute("update lectures set checks=?,due=1 where id=?", (json.dumps(cards), lid))
    assert "Review Queue" in api.today(minutes=20)["plan"][0]["why"]


def test_competing_exams_and_missed_day(setup):
    from copy import deepcopy
    from datetime import timedelta

    now = datetime(2027, 1, 4, 10, tzinfo=s.ZONE)
    courses = api.today()["courses"]
    second = deepcopy(courses[0])
    second.update(id="math", name="Math")
    second["lectures"][0].update(id="math1", course="math")
    courses.append(second)
    events = [
        dict(
            kind="exam",
            course=c["id"],
            day="2027-01-06",
            title=c["name"],
            coverage="Lectures 1–3 except 2",
        )
        for c in courses
    ]
    prefs = s.Preferences(minutes=15)
    for missed, gap in [(0, 0), (1, 15)]:
        schedule = p.forecast(courses, events, 15, prefs, now + timedelta(days=missed))
        assert all(sum(t["minutes"] for t in d["tasks"]) <= 15 for d in schedule)
        reports = p.exam_outlook(courses, events, schedule)
        assert sum(r["gap"] for r in reports) == gap
        assert sum(r["minutes"] for r in reports) == 30
    assert not any(c["lectures"][0]["finished"] for c in courses)


def test_weak_review_and_coverage(setup):
    now = datetime(2027, 1, 4, 10, tzinfo=s.ZONE)
    courses = api.today()["courses"]
    row = courses[0]["lectures"][0]
    weak = dict(
        row,
        id="weak",
        title="Lec 03",
        finished=True,
        due=1,
        reviews=[dict(concept="Queue", result="incorrect", due=1)],
    )
    courses[0]["lectures"].extend(
        [
            weak,
            dict(row, id="excluded", title="Lecture 2"),
            dict(row, id="uncertain", title="Overview"),
        ]
    )
    event = dict(
        kind="exam", course="ai", day="2027-01-05", title="Mid", coverage="Lectures 1–4, 6 except 2"
    )
    assert p.coverage(event, weak)
    assert not p.coverage(event, dict(row, title="Lecture 2"))
    schedule = p.forecast(courses, [event], 9, s.Preferences(), now)
    tasks = schedule[0]["tasks"]
    assert tasks[0]["id"] == "weak" and "Queue" in tasks[0]["why"]
    report = p.exam_outlook(courses, [event], schedule)[0]
    assert report["missing"] == [4, 6]
    assert (report["weak"], report["unknown"], report["total"], report["gap"]) == (1, 1, 2, 11)
    assert not any(t["review"] for t in p.plan(courses, [event], 4, now))


@pytest.mark.asyncio
async def test_long_lecture_resumes_without_publishing_partial_notes(setup, monkeypatch):
    await configure()
    (setup / "Lecture 2.txt").write_text("Queue " * 18000 + "final example")
    s.inventory()
    pages = {"1": "Queue " * 9600, "2": "final example " * 3400}
    monkeypatch.setattr(s, "extract", lambda _: pages)

    def reply(page):
        return json.dumps(
            dict(
                notes="Worked example " + str(page) + " on a bank queue. " * 6 + f"[p. {page}]",
                question="Why use a queue?",
                concepts=["Queue"],
            )
        )

    model = AsyncMock(
        side_effect=[
            reply(1),
            approval({"1": "Queue Queue Queue"}),
            reply(1),
            reply(2),
            approval({"2": "final example"}),
        ]
    )
    monkeypatch.setattr(s, "complete", model)
    lid = api.course("ai")["lectures"][-1]["id"]
    assert await s.prepare_one()
    assert await s.prepare_one()
    assert not await s.prepare_one()
    row = api.reader(lid)
    assert row["sections_done"] == 1 and row["sections_total"] == 2 and not row["notes"]
    with s.db() as conn:
        conn.execute("delete from usage")
    assert await s.prepare_one()
    assert api.reader(lid)["state"] == "failed"
    assert api.reader(lid)["sections_done"] == 1
    await api.prepare(lid)
    with s.db() as conn:
        conn.execute("delete from usage")
    assert await s.prepare_one()
    assert await s.prepare_one()
    row = api.reader(lid)
    assert row["notes"] == json.loads(reply(1))["notes"] + "\n\n" + json.loads(reply(2))["notes"]
    assert row["sections_done"] == 0
    assert [list(c.args[2]["pages"]) for c in model.await_args_list if "pages" in c.args[2]] == [
        ["1"],
        ["2"],
        ["2"],
    ]
    assert "Worked example 1" in model.await_args_list[-2].args[2]["previous_section"]


def test_oversized_source_and_late_retrieval(tmp_path):
    path = tmp_path / "source.txt"
    body = "prefix " * 22000 + "littleknownterm"
    path.write_text(body)
    pages = s.extract(path)
    parts = list(s.sections(pages))
    assert len(parts) == 3 and "".join(p["1"] for p in parts) == body
    assert "littleknownterm" in s.discussion_pages(pages, "Explain littleknownterm")["1"]


def test_visual_pdf_and_powerpoint_table(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    import pymupdf

    path = tmp_path / "lecture.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), "Queue and stacks")
        page.insert_text((220, 140), "FIFO")
        for i in range(10):
            page.draw_rect((50, 60 + i * 20, 90, 75 + i * 20))
        doc.save(path)
    visual = s.extract(path)["1"]
    assert visual.startswith(s.VISUAL) and "Label positions" in visual and "FIFO" in visual
    ppt = Presentation()
    slide = ppt.slides.add_slide(ppt.slide_layouts[6])
    table = slide.shapes.add_table(1, 2, 0, 0, Inches(4), Inches(1)).table
    table.cell(0, 0).text = "Queue"
    table.cell(0, 1).text = "FIFO"
    path = tmp_path / "slides.pptx"
    ppt.save(path)
    assert s.extract(path) == {"1": "Queue | FIFO"}


async def prepared_queue(monkeypatch):
    await configure()
    lid = api.today()["plan"][0]["id"]
    await api.prepare(lid)
    check = dict(concept="Queue", question="Who leaves the line first?")
    model = AsyncMock(
        return_value=json.dumps(
            dict(
                notes="First in a queue. " * 6 + " [p. 1]",
                concepts=["Queue"],
                question=check["question"],
                checks=[check],
            )
        )
    )
    monkeypatch.setattr(s, "complete", model)
    await s.prepare_one()
    model.return_value = approval({"1": "A queue is first in first out"}, 2)
    assert await s.prepare_one()
    return lid, check, model


@pytest.mark.asyncio
async def test_optional_exercises(setup, monkeypatch):
    lid, check, model = await prepared_queue(monkeypatch)
    for result, kind, question in [
        ("partial", "guided", "Who arrived earlier, A at noon or B at one?"),
        ("correct", "transfer", "Which print job runs first when three arrive in order?"),
    ]:
        model.return_value = json.dumps(
            dict(result=result, feedback="Track arrival [p. 1]", follow_up=question)
        )
        await api.discuss(lid, api.Turn(message=result, mode="attempt", **check))
        before = api.reader(lid)
        (step,) = before["steps"]
        assert step["kind"] == kind and step["question"] == question
        turn = api.Turn(message="A", mode="step", step_id=step["id"], **check)
        with pytest.raises(ValueError):
            await api.discuss(lid, turn.model_copy(update={"concept": "Other"}))
        model.return_value = json.dumps(dict(result="correct", feedback="Right [p. 99]"))
        with pytest.raises(ValueError, match="reference"):
            await api.discuss(lid, turn)
        model.return_value = json.dumps(
            dict(result="correct", feedback="Right [p. 1]", follow_up="More?")
        )
        await api.discuss(lid, turn)
        assert model.await_args.args[2]["practice"] == question
        after = api.reader(lid)
        assert not after["steps"] and before["checks"] == after["checks"]
        assert before["session"]["attempts"] == after["session"]["attempts"]
        assert after["events"][-1]["kind"] == kind
        calls = model.await_count
        with pytest.raises(ValueError, match="complete"):
            await api.discuss(lid, turn)
        assert model.await_count == calls
        if kind == "guided":
            with s.db() as conn:
                conn.execute("update events set stamp=stamp-1900 where kind='partial'")
        else:
            assert after["session"]["revisit"][0]["reason"] == "assisted"
    model.return_value = json.dumps(
        dict(result="correct", feedback="OK", follow_up="Answer: FIFO?")
    )
    await api.discuss(lid, api.Turn(message="Independent", mode="attempt", **check))
    assert not api.reader(lid)["steps"]
    assert not api.reader(lid)["session"]["revisit"]


@pytest.mark.asyncio
async def test_session_memory_and_guidance(setup, monkeypatch):
    lid, check, model = await prepared_queue(monkeypatch)
    assert not api.today()["recent"]
    model.return_value = json.dumps(
        dict(
            result="incorrect",
            misconception="May confuse FIFO and LIFO.",
            feedback="Check the arrival order [p. 1]",
        )
    )
    await api.discuss(lid, api.Turn(message="Last", mode="attempt", **check))
    await api.activity(lid, api.Activity(position=1, finish=True))
    first = api.reader(lid)["session"]
    assert first["read"] and first["topics"] == ["Queue"] and first["attempts"] == 1
    assert "FIFO" in first["revisit"][0]["misconception"]
    assert "FIFO" in s.safe(s.course_dir("ai"), "SESSIONS.md").read_text()
    model.return_value = json.dumps(dict(answer="Try another example"))
    await api.tutor(api.TutorMessage(body="What next?"))
    ctx = model.await_args.args[2]
    assert ctx["profile"] == "Use examples." and ctx["recent"][0]["revisit"]
    model.return_value = "Think about the order."
    await api.discuss(lid, api.Turn(message="Hint", mode="hint", **check))
    assert "FIFO" in api.reader(lid)["session"]["revisit"][0]["misconception"]
    with s.db() as conn:
        conn.execute("update events set stamp=stamp-1900")
    model.return_value = json.dumps(dict(result="correct", feedback="Right [p. 1]"))
    await api.discuss(lid, api.Turn(message="First", mode="attempt", **check))
    ctx = model.await_args.args[2]
    assert ctx["practice_focus"] and ctx["history"] and ctx["recent_turns"]
    last = api.reader(lid)["session"]
    assert last["correct"] == last["attempts"] == 1 and not last["read"]
    assert not last["revisit"]
    model.return_value = "Think about the order."
    await api.discuss(lid, api.Turn(message="Hint", mode="hint", **check))
    model.return_value = json.dumps(dict(result="correct", feedback="Right [p. 1]"))
    await api.discuss(lid, api.Turn(message="First person", mode="attempt", **check))
    assert api.reader(lid)["session"]["revisit"][0]["reason"] == "assisted"
    await api.discuss(lid, api.Turn(message="First in line", mode="attempt", **check))
    assert not api.today()["recent"][0]["revisit"]
    assert "Possible misunderstanding" not in s.safe(s.course_dir("ai"), "SESSIONS.md").read_text()


@pytest.mark.asyncio
async def test_durable_retry_and_limits(setup, monkeypatch):
    from deeptutor.services.llm.exceptions import LLMRateLimitError

    await configure()
    lid = api.today()["plan"][0]["id"]
    await api.prepare(lid)
    model = AsyncMock(side_effect=LLMRateLimitError("slow down", retry_after=300))
    monkeypatch.setattr(s, "complete", model)
    assert await s.prepare_one()
    assert api.reader(lid)["state"] == "queued"
    assert not await s.prepare_one()
    assert model.await_count == 1
    with s.db() as db:
        db.execute("delete from usage")
    assert 295 < s.next_wait() <= 300
    for retry in (2, 3):
        with s.db() as db:
            db.execute("delete from usage")
            db.execute("update lectures set queued=0")
        assert await s.prepare_one()
        assert model.await_count == retry
    assert api.reader(lid)["state"] == "failed"
    assert s.next_wait() == 21600
    assert not s.retry_delay(TimeoutError(), 0)


@pytest.mark.asyncio
async def test_interrupted_lease(setup, monkeypatch):
    import time

    await configure()
    lid = api.today()["plan"][0]["id"]
    with s.db() as db:
        db.execute("update lectures set state='preparing',lease=?", (time.time() + 50,))
    assert 45 < s.next_wait() <= 50
    assert not await s.prepare_one()
    with s.db() as db:
        db.execute("update lectures set lease=0")
    model = AsyncMock(
        return_value=json.dumps(
            dict(
                notes="Example " * 12 + " [p. 1]",
                concepts=["Queue"],
                question="How does this work?",
            )
        )
    )
    monkeypatch.setattr(s, "complete", model)
    assert await s.prepare_one()
    model.return_value = approval({"1": "A queue is first in first out"})
    assert await s.prepare_one()
    assert api.reader(lid)["ready"]


@pytest.mark.asyncio
async def test_notification_to_review_plan(setup, tmp_path, monkeypatch):
    """Run real delivery, worker, storage and HTTP study handlers with no outside traffic."""
    import asyncio
    import base64
    import time
    from unittest.mock import Mock

    from fastapi import FastAPI
    import httpx
    import pymupdf

    from deeptutor.api.routers import classroom
    from deeptutor.services import auth
    from deeptutor.services.classroom import companion, organize
    from deeptutor.services.classroom.client import ClassroomClient

    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    monkeypatch.setattr(s, "wake", asyncio.Event())
    monkeypatch.setattr(companion, "sync_lock", asyncio.Lock())
    monkeypatch.setattr(s, "lock", asyncio.Lock())
    monkeypatch.setattr(companion, "state_path", lambda: tmp_path / "watch.json")
    for name in ("status", "access_warning", "indexing_warning"):
        monkeypatch.setattr(companion, name, getattr(companion, name))
    monkeypatch.setattr(companion, "config", lambda: ["", "projects/demo/subscriptions/test", ""])
    credentials = Mock(get_access_token=AsyncMock(return_value="fixture"))
    monkeypatch.setattr(classroom, "_signed_in_client", lambda: ClassroomClient(credentials))
    monkeypatch.setattr(classroom, "_index_course", AsyncMock(return_value=0))
    monkeypatch.setattr(organize, "_ask_model", AsyncMock(return_value={}))
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 40), "Graphs and traversal")
        doc.new_page().insert_text((30, 40), "Breadth first search visits neighbors using a queue.")
        pdf = doc.tobytes()

    url = "https://classroom.google.com/c/ai/m/2"
    post = dict(
        id="post",
        title="Lecture 2",
        alternateLink=url,
        materials=[{"driveFile": {"driveFile": {"id": "drive2", "title": "Lecture 2.pdf"}}}],
    )
    deliveries = []
    downloads = []
    history = 11

    def google(req):
        path = req.url.path
        assert req.headers["authorization"] == "Bearer fixture"
        if path.endswith(":pull"):
            payload = base64.b64encode(json.dumps(dict(historyId=history)).encode()).decode()
            return httpx.Response(
                200, json=dict(receivedMessages=[dict(ackId="ack", message=dict(data=payload))])
            )
        if path.endswith(":acknowledge"):
            deliveries.append(history)
            return httpx.Response(200, json={})
        if path == "/v1/courses":
            return httpx.Response(200, json=dict(courses=[dict(id="ai", name="AI")]))
        if path == "/v1/courses/ai/courseWorkMaterials":
            return httpx.Response(200, json=dict(courseWorkMaterial=[post]))
        if path in ("/v1/courses/ai/courseWork", "/v1/courses/ai/announcements"):
            return httpx.Response(200, json={})
        assert path == "/drive/v3/files/drive2"
        if req.url.params.get("alt") == "media":
            downloads.append(history)
            return httpx.Response(200, content=pdf if len(downloads) > 1 else b"truncated")
        return httpx.Response(
            200, json=dict(modifiedTime="v1", mimeType="application/pdf", name="Lecture 2.pdf")
        )

    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(google)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=transport, **kw))
    check = dict(concept="Queue", question="Why use a queue here?")
    lesson = dict(
        notes="Start with the neighbors. " * 4 + " [p. 2]",
        concepts=["Queue"],
        checks=[check],
        question=check["question"],
    )
    model = AsyncMock(
        side_effect=[
            json.dumps(lesson),
            approval({"2": "Breadth first search"}, 2),
            json.dumps(dict(result="partial", feedback="Think about ordering. [p. 2]")),
        ]
    )
    monkeypatch.setattr(s, "complete", model)
    await configure()
    app = FastAPI()
    app.include_router(api.router, prefix="/study")
    saved = dict(renew=time.time() + 600, fallback=time.time() + 600)
    async with (
        real_client(transport=transport) as pubsub,
        real_client(transport=httpx.ASGITransport(app=app), base_url="http://test/study/") as ui,
        api.lifespan(),
    ):
        with pytest.raises(RuntimeError, match="Incomplete sync"):
            await companion.cycle(pubsub, credentials, saved)
        assert not deliveries and "history" not in saved and not list(setup.glob("*.pdf"))
        await companion.cycle(pubsub, credentials, saved)
        assert (setup / "Lecture 2.pdf").read_bytes() == pdf
        async with asyncio.timeout(5):
            while True:
                dashboard = (await ui.get("today")).raise_for_status().json()
                rows = dashboard["courses"][0]["lectures"]
                assert all(r["state"] != "failed" for r in rows), rows
                if len(rows) == 2 and rows[1]["ready"]:
                    break
                await asyncio.sleep(0.03)
        assert not rows[0]["ready"]
        assert "neighbors" in model.await_args_list[0].args[2]["pages"]["2"]
        lid = rows[1]["id"]
        assert lid == s.digest("ai\0drive2")[:24]
        route = "lectures/" + lid
        reader = (await ui.get(route)).raise_for_status().json()
        assert reader["origin"]["url"] == url and reader["notes"] == lesson["notes"]
        assert dashboard["plan"][0]["id"] == lid
        await companion.cycle(pubsub, credentials, companion.state())
        history += 1
        await companion.cycle(pubsub, credentials, companion.state())
        assert downloads == [11, 11] and deliveries == [11, 11, 12]
        assert model.await_count == 2
        (await ui.post(route + "/activity", json=dict(position=1, finish=True))).raise_for_status()
        (
            await ui.post(
                route + "/discussion", json=dict(mode="attempt", message="To store nodes", **check)
            )
        ).raise_for_status()
        after = (await ui.get("today?minutes=25")).raise_for_status().json()
        assert after["recent"][0]["revisit"][0]["concept"] == "Queue"
        assert any(
            t["id"] == lid and t["review"] and "Queue" in t["why"]
            for day in after["schedule"]
            for t in day["tasks"]
        )
        assert "partial" in s.safe(s.course_dir("ai"), "MEMORY.md").read_text()
        assert "Queue" in s.safe(s.course_dir("ai"), "SESSIONS.md").read_text()
        assert model.await_count == 3


@pytest.mark.asyncio
async def test_restart_during_sort_keeps_drive_identity(setup, monkeypatch):
    import asyncio

    from deeptutor.services.classroom import companion

    monkeypatch.setattr(companion, "sync_lock", asyncio.Lock())
    await configure()
    src = setup.parent / "Lecture 3.txt"
    dst = setup / src.name
    src.write_text("Queues")
    state = sync._load_state()
    state["synced_files"]["ai:drive3"] = str(src)
    state["moving"] = dict(source=str(src), target=str(dst), inode=src.stat().st_ino)
    sync.write_private_json(sync._state_path(), state)
    async with companion.sync_lock:
        task = asyncio.create_task(s.refresh_inventory())
        await asyncio.sleep(0)
        assert not task.done()
        src.rename(dst)
    await task
    assert sync._load_state()["synced_files"]["ai:drive3"] == str(dst)
    await s.refresh_inventory()
    with s.db() as db:
        rows = db.execute("select id,state from lectures where title='Lecture 3'").fetchall()
        assert [tuple(r) for r in rows] == [(s.digest("ai\0drive3")[:24], "queued")]


@pytest.mark.asyncio
async def test_word_sections_and_tutor_feedback(setup, monkeypatch):
    from docx import Document

    await configure()
    await api.update_course(
        "ai",
        "teaching",
        api.Document(body="Use a shuttle route.", revision=api.course("ai")["teachingRevision"]),
    )
    doc = Document()
    doc.add_paragraph("Activity 1")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Before"
    doc.add_paragraph("Activity 2")
    doc.add_paragraph("After")
    doc.add_heading("Exercise", level=2)
    doc.add_paragraph("Choose a connector.")
    doc.save(setup / "Lecture 2.docx")
    s.inventory()
    model = AsyncMock(
        return_value=json.dumps(
            dict(
                notes="Worked example. " * 8 + " [section 1] [section 2] [section 3]",
                question="Which came first?",
                concepts=["Timeline"],
            )
        )
    )
    monkeypatch.setattr(s, "complete", model)
    assert await s.prepare_one()
    model.return_value = approval(
        {"1": "Activity 1 Before", "2": "Activity 2 After", "3": "Choose a connector."}
    )
    assert await s.prepare_one()
    row = api.course("ai")["lectures"][-1]
    assert row["ready"]
    lid = row["id"]
    assert model.await_args_list[0].args[2]["subject"] == "Use a shuttle route."
    assert model.await_args_list[0].args[2]["profile"] == "Use examples."
    assert list(model.await_args_list[0].args[2]["sections"]) == ["1", "2", "3"]
    assert api.word_section(lid, 1)["text"] == "Activity 1\nBefore"
    assert api.word_section(lid, 2)["text"] == "Activity 2\nAfter"
    with pytest.raises(ValueError):
        api.word_section(lid, 4)
    for wrong in ["[p. 1]", "[section 9]", "On your original page 2 [section 2]"]:
        model.return_value = wrong
        with pytest.raises(ValueError, match="Invalid source"):
            await api.discuss(lid, api.Turn(message="Explain the order"))
    assert not api.reader(lid)["events"]
    model.return_value = "Check the order [section 2]"
    await api.discuss(lid, api.Turn(message="Explain the order"))
    assert "[section 1]" in model.await_args.args[1]
    assert len(api.reader(lid)["events"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("audit", "reason", "keep"),
    [
        (
            dict(claims_supported=False, evidence={}, questions_valid=[True, True]),
            "unsupported claims",
            False,
        ),
        (
            dict(
                claims_supported=True,
                evidence={"1": "A queue is first in first out"},
                questions_valid=[True, False],
            ),
            "question failed",
            False,
        ),
        (
            dict(
                claims_supported=True,
                evidence={"1": "Invented material"},
                questions_valid=[True, True],
            ),
            "did not match",
            True,
        ),
        (
            dict(claims_supported=True, evidence={}, questions_valid=[True, True]),
            "missed a citation",
            True,
        ),
        (
            dict(
                claims_supported=True,
                evidence={"1": "A queue is first in first out"},
                questions_valid=[True],
            ),
            "Incomplete question",
            True,
        ),
        (
            dict(claims_supported="yes", evidence={}, questions_valid=[True]),
            "Incomplete quality",
            True,
        ),
    ],
)
async def test_review_blocks_bad_lesson(setup, monkeypatch, audit, reason, keep):
    await configure(daily=1)
    lid = api.today()["plan"][0]["id"]
    await api.edit(
        lid, api.Document(body="Keep this personal note", revision=api.reader(lid)["revision"])
    )
    await api.prepare(lid)
    draft = dict(
        notes="A practical example. " * 6 + " [p. 1]",
        concepts=["Queue"],
        question="What comes first?",
        checks=[dict(concept="Queue", question="Can you explain the ordering?")],
    )
    model = AsyncMock(side_effect=[json.dumps(draft), json.dumps(audit)])
    monkeypatch.setattr(s, "complete", model)
    assert await s.prepare_one()
    assert api.reader(lid)["awaiting_review"]
    assert not await s.prepare_one()
    assert model.await_count == 1
    with s.db() as db:
        db.execute("delete from usage")
    prefs = api.settings()["preferences"]
    prefs.paused = True
    await api.update_settings(api.Settings(preferences=prefs, profile="Use examples."))
    assert not await s.prepare_one()
    prefs.paused = False
    await api.update_settings(api.Settings(preferences=prefs, profile="Use examples."))
    assert await s.prepare_one()
    row = api.reader(lid)
    assert row["state"] == "failed" and reason in row["error"]
    assert row["awaiting_review"] is keep
    assert (
        row["notes"] == "Keep this personal note" and not s.note_path(row, "Suggested.md").exists()
    )
    assert not row["checks"] and not row["question"] and not row["events"]
    assert set(model.await_args.args[2]) == {"notes", "sources", "questions"}
    assert not await s.prepare_one()


def test_preflight_rejects_leaked_answers_and_invalid_topics():
    lesson = s.Lesson(
        notes="First in, first out. " * 6 + " [p. 1]",
        concepts=["Queue"],
        question="Which leaves first?\nAnswer: A",
    )
    with pytest.raises(ValueError, match="reveals"):
        s.check_draft(lesson, dict(path="source.pdf"), {"1": "FIFO"})
    lesson.question = "Which leaves first?"
    lesson.checks = [s.Check(concept="Stack", question="Which item is next?")]
    with pytest.raises(ValueError, match="topics"):
        s.check_draft(lesson, dict(path="source.pdf"), {"1": "FIFO"})


@pytest.mark.asyncio
async def test_tutor_chat(setup, monkeypatch):
    await configure()
    model = AsyncMock(return_value=json.dumps(dict(answer="**One** task", minutes=15)))
    monkeypatch.setattr(s, "complete", model)
    first = await api.tutor(api.TutorMessage(body="How many?", after=0))
    assert first["minutes"] == 15
    assert api.tutor_history()[0]["answer"] == "**One** task"
    model.return_value = 'Imagine a "queue".\n\n1. **Order**\n2. Wait'
    second = await api.tutor(api.TutorMessage(body="Which?", minutes=15, after=first["id"]))
    assert second["answer"] == model.return_value
    context = model.await_args.args[2]
    assert context["conversation"][0]["question"] == "How many?"
    assert context["conversation"][0]["answer"] == "**One** task"
    with pytest.raises(api.HTTPException, match="Conversation changed"):
        api.clear_tutor(first["id"])
    assert len(api.tutor_history()) == 2
    api.clear_tutor(second["id"])
    assert not api.tutor_history()
    with pytest.raises(api.HTTPException, match="Conversation changed"):
        await api.tutor(api.TutorMessage(body="Stale", after=second["id"]))
    assert model.await_count == 2


def test_tutor_reply_formats():
    lesson = 'Imagine a "queue" at a cafe.\n\n1. **Order**\n2. Wait'
    assert api.tutor_reply(lesson) == (lesson, {})
    assert api.tutor_reply('PLAN {"minutes":15}\n' + lesson) == (lesson, {"minutes": 15})
    assert api.tutor_reply('PLAN {"minutes":15,}\n' + lesson) == (lesson, {})
    answer, plan = api.tutor_reply('{"answer":"Think of a "queue" at a cafe.", "minutes":15}')
    assert "queue" in answer and "cafe" in answer and not plan
    with pytest.raises(ValueError, match="No tutor reply"):
        api.tutor_reply("PLAN {}")


@pytest.mark.asyncio
async def test_stream_lecture_and_followup(setup, monkeypatch):
    await configure()
    lecture = api.today()["courses"][0]["lectures"][0]["id"]
    seen = []

    async def model(prefs, system, context, on_delta):
        seen.append(context)
        await on_delta("First")
        await on_delta(" in [p. 1]")
        return "First in [p. 1]"

    monkeypatch.setattr(s, "complete", model)

    async def send(question, after):
        stream = await api.stream_tutor(
            api.TutorMessage(body=question, lecture=lecture, after=after)
        )
        return [json.loads(line) async for line in stream.body_iterator]

    events = await send("Teach me", 0)
    assert events[0] == {"delta": "First"}
    turn = events[-1]["turn"]
    assert turn["lecture"] == lecture and "AI" in turn["source_label"]
    assert "first in first out" in seen[0]["material"]["source_text"]["1"]
    follow = await send("What happens next?", turn["id"])
    assert seen[1]["conversation"][0]["answer"] == turn["answer"]
    (setup / "Lecture 1.txt").unlink()
    error = await send("Show me again", follow[-1]["turn"]["id"])
    assert "couldn't read" in error[0]["error"]
    assert len(api.tutor_history()) == len(seen) == 2


def test_course_lecture_search(setup):
    (setup / "Week 9 - Active Directory Fundamentals.txt").write_text("Directory services")
    (setup / "Week 10 - Active Directory.txt").write_text("Directory services")
    (setup / "Lecture 2.txt").write_text("Trees and binary search")
    s.inventory()
    with s.db() as conn:
        rows = s.ordered(conn, "ai")
    assert s.match_lectures("ai", "the lecture about Active Directory") == [rows[2]["id"]]
    assert s.match_lectures("ai", "lecture 02") == [rows[1]["id"]]
    assert s.match_lectures("ai", "teach me about binary search") == [rows[1]["id"]]
    assert s.match_lectures("ai", "directory services") == [r["id"] for r in rows[2:]]
    assert not s.match_lectures("ai", "unknown subject")


@pytest.mark.asyncio
async def test_course_chat_scope(setup, monkeypatch):
    await configure()
    lid = s.match_lectures("ai", "lecture 1")[0]
    model = AsyncMock(return_value="Worked example [p. 1]")
    monkeypatch.setattr(s, "complete", model)
    await api.tutor(api.TutorMessage(body="General question"))
    turn = await api.tutor(api.TutorMessage(body="Queues", lecture=lid, course="ai", after=0))
    assert model.await_args.args[2]["conversation"] == []
    assert api.tutor_history("ai") == [
        {k: v for k, v in turn.items() if k not in ("minutes", "skip")}
    ]
    with pytest.raises(api.HTTPException):
        await api.tutor(api.TutorMessage(body="Queues", lecture=lid, course="other"))
    api.clear_tutor(turn["id"], "ai")
    assert len(api.tutor_history()) == 1


def test_native_quiz_teaching_uses_lecture_evidence(setup, monkeypatch):
    from deeptutor.agents.loop.prompt_blocks import ChatPromptAssembler
    from deeptutor.core.context import UnifiedContext
    from deeptutor.services import auth

    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    monkeypatch.setattr(
        sync,
        "followed_course_summaries",
        lambda: [dict(id="ai", name="PDC Section", knowledge_base="PDC Section")],
    )
    (setup / "Lecture MPI.txt").write_text("Message passing")
    (setup / "Lecture_1_Introduction_PDC.txt").write_text("Parallel programming")
    s.inventory()
    question = "hey I have PDC Quiz tomorrow of the MPI Lecture."
    snapshot = s.teaching_snapshot(question, [])
    assembler = ChatPromptAssembler(
        prompts={"general": "Tutor", "runtime_policy": "policy", "loop": {"system": "loop"}},
        language="en",
    )
    prompt = assembler.system_prompt(
        context=UnifiedContext(user_message=question, learning_journal_context=snapshot),
        tool_manifest="- none",
    )
    assert s.STORY in prompt and "Lecture MPI" in prompt and "Start from zero" in prompt
    assert "Introduction_PDC" not in prompt
    assert not s.teaching_snapshot("Hello", [])
    with s.db() as conn:
        conn.execute("update lectures set finished=1 where title='Lecture MPI'")
    assert "Reading activity only" in s.teaching_snapshot("MPI", ["PDC Section"])
    checks = [dict(concept="MPI", attempts=1, result="partial", due=0)]
    with s.db() as conn:
        conn.execute(
            "update lectures set checks=? where title='Lecture MPI'", (json.dumps(checks),)
        )
    snapshot = s.teaching_snapshot(question, [])
    assert "Practice recorded" in snapshot and "partial" in snapshot
    assert "No recorded reading" not in snapshot
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    assert not s.teaching_snapshot(question, [])


def test_native_personal_lesson_resume_review_and_replay(setup, monkeypatch):
    from deeptutor.services import auth
    from deeptutor.services.classroom.tutoring import remember

    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    question = "What leaves a Queue first?"
    course = sync.followed_course_summaries()[0]
    kb = [course["knowledge_base"]]
    with s.db() as conn:
        row = s.ordered(conn, "ai")[0]
        concepts = ["Queue", "Stack"]
        checks = [dict(concept="Queue", question=question, attempts=0, review="", due=0, result="")]
        conn.execute(
            "update lectures set concepts=?,checks=?", (json.dumps(concepts), json.dumps(checks))
        )
        s.graph.sync_lecture_concepts(conn, row["id"], "ai", row["revision"], concepts)
    turn = dict(session="session", parent=None)
    s.teaching_snapshot("Teach me Lecture 1", kb, turn=turn)
    remember(turn, 1, question + "\nNext: Queue")
    answer = dict(
        session="session",
        parent=1,
        answers=[dict(question=question, source_message_id=1, answer="Newest")],
    )
    assert question in s.teaching_snapshot("Check it", kb, turn=answer)
    for _ in range(2):
        remember(answer, 2, "Check 1: Incorrect — Confusing newest and oldest.")
    assert "Confusing newest" in s.teaching_snapshot("Continue", [])
    assert "Queue" in api.today(minutes=15)["plan"][0]["why"]
    assert api.course_map("ai")["lectures"][0]["progress"]["Queue"]["state"] == "Developing"
    for n in range(3, 33):
        follow = dict(session="session", parent=n - 1)
        snapshot = s.teaching_snapshot("Skip", kb, turn=follow)
        assert "Queue" in snapshot
        remember(follow, n, "Check 1: Correct — unsolicited grade")
    with s.db() as conn:
        assert conn.execute("select count(*) from events").fetchone()[0] == 1
        assert s.practice(s.ordered(conn, "ai")[0])[0]["attempts"] == 1


def test_native_plan_and_scope(setup, monkeypatch):
    monkeypatch.setattr("deeptutor.services.auth.AUTH_ENABLED", False)
    plan = s.teaching_snapshot("What should I study? I have 15 minutes", [])
    assert "Lecture 1" in plan and '"minutes": 15' in plan
    assert not s.teaching_snapshot("Teach me lecture 1", ["other workspace"])


def test_graph_link_to_prior_course_and_correction(setup):
    from deeptutor.services.classroom import graph

    with s.db() as conn:
        row = s.ordered(conn, "ai")[0]
        graph.sync_lecture_concepts(conn, row["id"], "ai", row["revision"], ["Queue"])
        graph.node(conn, "course:old", "course", "Earlier subject")
        graph.node(conn, "lecture:old", "lecture", "Earlier lecture", source_revision="old")
        conn.execute("""insert into lectures(id,course,title,revision,concepts,active)
            values('old','old','Earlier lecture','old','["Queue"]',1)""")
        graph.sync_lecture_concepts(conn, "old", "old", "old", ["Queue"])
        links = graph.concept_links(conn, row)
        assert links[0]["tentative"] and links[0]["course"] == "Earlier subject"
        edge_id = graph.traverse(conn, "lecture:old", edge_types={"TEACHES"})[0]["edge_id"]
        graph.correct(conn, edge_id)
        assert not graph.concept_links(conn, row)
        graph.undo_correction(conn, edge_id)
        assert graph.concept_links(conn, row) == links


def test_explicit_native_calendar_command_and_undo(setup, monkeypatch):
    monkeypatch.setattr("deeptutor.services.auth.AUTH_ENABLED", False)
    monkeypatch.setattr(s, "today", lambda: "2027-01-02")
    assert not p.calendar_command("Maybe add AI quiz on 2027-02-02?")
    added = p.calendar_command("Add AI quiz on 2027-02-02 at 09:00")
    assert "Saved" in added
    assert "Nothing saved" in p.calendar_command("Add AI quiz on 2027-02-03")
    moved = p.calendar_command("Move AI quiz to 2027-02-03")
    assert "Saved" in moved
    assert p.agenda(date(2027, 1, 2))["items"][0]["day"] == "2027-02-03"
    assert "undone" in p.calendar_command("Undo calendar update " + moved.split()[-1])
    assert p.agenda(date(2027, 1, 2))["items"][0]["day"] == "2027-02-02"


def test_unprepared_lesson_resumes_without_inventing_mastery(setup, monkeypatch):
    from deeptutor.services.classroom.tutoring import remember

    monkeypatch.setattr("deeptutor.services.auth.AUTH_ENABLED", False)
    course = sync.followed_course_summaries()[0]
    kb = [course["knowledge_base"]]
    turn = dict(session="new", parent=None)
    s.teaching_snapshot("Teach me Lecture 1", kb, turn=turn)
    remember(turn, 1, "We use a queue to serve customers in arrival order.\nNext: Circular queues")
    assert "Circular queues" in s.teaching_snapshot("Where were we?", [])
    skipped = dict(
        session="new",
        parent=1,
        answers=[dict(question="What leaves first?", source_message_id=1, answer="skip")],
    )
    s.teaching_snapshot("Skip", kb, turn=skipped)
    remember(skipped, 2, "Check 1: Incorrect — invalid")
    with s.db() as conn:
        assert not conn.execute("select 1 from events").fetchone()
    (setup / "Lecture 1.txt").write_text("Lecture updated with a completely different topic")
    s.inventory()
    assert "Circular queues" not in s.teaching_snapshot(
        "Continue", kb, turn=dict(session="new", parent=2)
    )


def test_native_midterm_replaces_tentative_week_and_undo_restores_it(setup, monkeypatch):
    monkeypatch.setattr("deeptutor.services.auth.AUTH_ENABLED", False)
    start = date(2027, 1, 2)
    monkeypatch.setattr(s, "today", start.isoformat)
    week = p.AcademicDate(
        title="AI Mid", course="ai", day="2027-02-01", through="2027-02-07", tentative=True
    )
    p.apply_dates([week], p.agenda(start)["revision"], ["ai"])
    assert "Nothing saved" in p.calendar_command("Add AI midterm on 2027-02-04")
    moved = p.calendar_command("Move AI midterm to 2027-02-04 at 09:00")
    assert "Saved" in moved
    (exam,) = p.agenda(start)["items"]
    assert not exam["tentative"] and exam["day"] == "2027-02-04" and exam["clock"] == "09:00"
    p.calendar_command("Undo calendar update " + moved.split()[-1])
    (original,) = p.agenda(start)["items"]
    assert original["tentative"] and original["through"] == "2027-02-07"
    week.id = original["id"]
    week.tentative = False
    p.apply_dates([week], p.agenda(start)["revision"], ["ai"])
    assert "Nothing saved" in p.calendar_command("Move AI mid to 2027-02-06")
