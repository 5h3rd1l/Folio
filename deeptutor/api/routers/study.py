"""Local single-user study surfaces. No generic agent actions or arbitrary paths."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import tempfile
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from deeptutor.services.classroom import planning as p
from deeptutor.services.classroom import study as s
from deeptutor.services.classroom import sync
from deeptutor.services.file_io import atomic_write_text


async def personal():
    from deeptutor.services.auth import AUTH_ENABLED

    if AUTH_ENABLED:
        raise HTTPException(403, "Study Companion requires a personal deployment.")
    try:
        yield
    except HTTPException:
        raise
    except ValidationError as e:
        raise HTTPException(422, "Invalid response. Check the supplied data.") from e
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e)[:180]) from e
    except Exception as e:
        raise HTTPException(
            503, "Unable to complete this task. Check the file, model or connection."
        ) from e


router = APIRouter(dependencies=[Depends(personal)])


@asynccontextmanager
async def lifespan():
    from deeptutor.services.auth import AUTH_ENABLED

    if AUTH_ENABLED:
        yield
        return
    task = asyncio.create_task(s.worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@router.get("/settings")
def settings():
    with s.db() as conn:
        return dict(
            preferences=s.preferences(conn),
            models=s.models(),
            used=s.used(conn),
            profile=s.text(s.safe("PROFILE.md")),
        )


class Settings(BaseModel):
    preferences: s.Preferences
    profile: str = Field(max_length=5000)


class GraphCorrection(BaseModel):
    edge_id: int = Field(gt=0)
    source: str | None = None
    target: str | None = None
    type: str | None = None


@router.get("/graph/{node_id}")
def graph_view(node_id: str, max_hops: int = 1, limit: int = 12):
    """Inspect bounded personal graph context; no raw database access is exposed."""
    if max_hops < 0 or max_hops > 2 or limit < 1 or limit > 50:
        raise HTTPException(422, "Traversal bounds are limited to two hops and fifty nodes.")
    with s.db() as conn:
        return {
            "node": dict(
                conn.execute("select * from graph_nodes where id=?", (node_id,)).fetchone() or {}
            ),
            "neighbors": s.graph.traverse(conn, node_id, max_hops=max_hops, limit=limit),
        }


@router.post("/graph/rebuild")
def graph_rebuild():
    with s.db() as conn:
        return {"lectures": s.graph.rebuild_from_lectures(conn)}


@router.post("/graph/correct")
def graph_correct(body: GraphCorrection):
    replacement = None
    if any(value is None for value in (body.source, body.target, body.type)):
        if any(value is not None for value in (body.source, body.target, body.type)):
            raise HTTPException(422, "Replacement relationships require source, target and type.")
    else:
        replacement = (body.source, body.target, body.type)
    with s.db() as conn:
        if not conn.execute("select 1 from graph_edges where id=?", (body.edge_id,)).fetchone():
            raise HTTPException(404, "Graph relationship not found.")
        try:
            s.graph.correct(conn, body.edge_id, replacement=replacement)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return {"corrected": body.edge_id}


@router.post("/graph/undo/{edge_id}")
def graph_undo(edge_id: int):
    with s.db() as conn:
        s.graph.undo_correction(conn, edge_id)
    return {"restored": edge_id}


@router.put("/settings")
async def update_settings(body: Settings):
    prefs = body.preferences
    if (prefs.automatic or prefs.model_id) and not prefs.paused:
        s.selection(prefs)
    async with s.lock:
        await s.refresh_inventory()
        with s.db() as conn:
            s.save(s.safe("TEACHING.md"), prefs.teaching)
            s.save(s.safe("PROFILE.md"), body.profile)
            conn.execute(
                "insert or replace into preferences values(1,?)", (prefs.model_dump_json(),)
            )
    s.wake.set()
    return settings()


@router.get("/courses/{cid}/map")
def course_map(cid: str):
    s.course_dir(cid)
    events = [
        e
        for e in p.agenda(datetime.now(s.ZONE).date())["items"]
        if e.get("course") == cid and e.get("kind") in ("exam", "quiz") and e.get("coverage")
    ]
    results = []
    followed = set(sync.followed_course_ids())
    with s.db() as conn:
        for row in s.ordered(conn, cid):
            item = p.summary(row)
            progress = s.graph.progress(conn, row)
            if item["concepts"] or progress:
                results.append(
                    dict(
                        id=row["id"],
                        title=row["title"],
                        topics=list(dict.fromkeys([*item["concepts"], *progress])),
                        links=[
                            link
                            for link in s.graph.concept_links(conn, row)
                            if not link.get("course_id") or link["course_id"] in followed
                        ],
                        progress=progress,
                        exams=[e["title"] for e in events if p.coverage(e, item) is True],
                    )
                )
    return {"lectures": results}


@router.get("/today")
def today(minutes: int | None = None, skip: str = ""):
    return p.dashboard(minutes, skip)


@router.get("/courses/{cid}")
def course(cid: str):
    directory = s.course_dir(cid)
    data = sync._load_state()["courses"][cid]
    with s.db() as conn:
        lectures = [p.summary(row) for row in s.ordered(conn, cid)]
    return dict(
        name=data["name"],
        knowledge_base=data["knowledge_base"],
        lectures=lectures,
        teaching=s.text(s.safe(directory, "TEACHING.md")),
        teachingRevision=s.digest(s.text(s.safe(directory, "TEACHING.md"))),
        memory=s.text(s.safe(directory, "MEMORY.md")),
        links=[
            item for item in data.get("posts", {}).values() if item["url"].startswith("https://")
        ],
    )


class Document(BaseModel):
    body: str = Field(max_length=120000)
    revision: str | None = None


@router.put("/courses/{cid}/{kind}")
async def update_course(cid: str, kind: Literal["teaching", "memory"], body: Document):
    async with s.lock:
        path = s.safe(s.course_dir(cid), kind.upper() + ".md")
        s.save(path, body.body, body.revision)
    return {"saved": True}


@router.get("/lectures/{lid}")
def reader(lid: str):
    with s.db() as conn:
        row = s.lecture(conn, lid)
        events = [
            dict(x)
            for x in conn.execute(
                "select kind,body,stamp from events where lecture=? order by id", (lid,)
            )
        ]
        session = s.recap(conn, row)
        steps = s.pending_steps(conn, row)
        names = {v.strip().casefold() for v in json.loads(row["concepts"]) if v.strip()}
        related = []
        if names:
            for course in sync.followed_course_summaries():
                for other in s.ordered(conn, course["id"]):
                    shared = [
                        v for v in json.loads(other["concepts"]) if v.strip().casefold() in names
                    ]
                    if other["id"] != lid and shared:
                        related.append(
                            dict(
                                id=other["id"],
                                title=other["title"],
                                subject=course["name"],
                                shared=shared,
                            )
                        )
            related.sort(key=lambda item: -len(item["shared"]))
    draft = json.loads(row["draft"] or "{}")
    notes = s.text(s.note_path(row))
    course = sync._load_state()["courses"][row["course"]]
    provenance = next(
        (
            v
            for key, v in course.get("inventory", {}).items()
            if s.digest(row["course"] + "\0" + key)[:24] == lid
        ),
        {},
    )
    return dict(
        **p.summary(row),
        notes=notes,
        origin=provenance,
        subject={
            "id": row["course"],
            "name": course.get("name") or course["knowledge_base"],
            "knowledge_base": course["knowledge_base"],
        },
        revision=s.digest(notes),
        suggested=s.text(s.note_path(row, "Suggested.md")) if row["state"] == "suggested" else "",
        question=row["question"],
        awaiting_review="pending" in draft,
        sections_done=len(draft.get("parts", [])),
        sections_total=draft.get("total", 0),
        as_of=time.time(),
        checks=[{k: v for k, v in c.items() if k != "review"} for c in s.practice(row)],
        events=events,
        steps=steps,
        session=session,
        related=related,
    )


class Backfill(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


@router.post("/courses/{cid}/prepare")
async def backfill(cid: str, body: Backfill):
    async with s.lock:
        with s.db() as conn:
            prefs = s.preferences(conn)
            s.selection(prefs)
            queued = 0
            for lid in dict.fromkeys(body.ids):
                row = s.lecture(conn, lid)
                if row["course"] != cid:
                    raise ValueError("Lecture belongs to another course")
                if row["state"] != "unprepared" or s.note_path(row).exists():
                    continue
                conn.execute(
                    "update lectures set state='queued',queued=? where id=?", (time.time(), lid)
                )
                queued += 1
    s.wake.set()
    return {"queued": queued}


@router.get("/lectures/{lid}/sections/{number}")
def word_section(lid: str, number: int):
    with s.db() as conn:
        row = s.lecture(conn, lid)
    if s.citation_label(row) != "section":
        raise ValueError("This lecture has no Word sections.")
    sections = s.extract(s.source(row))
    if str(number) not in sections:
        raise ValueError("Section unavailable. Check the original document.")
    return dict(text=sections[str(number)])


@router.post("/lectures/{lid}/prepare")
async def prepare(lid: str):
    async with s.lock:
        with s.db() as conn:
            row = s.lecture(conn, lid)
            prefs = s.preferences(conn)
            s.selection(prefs)
            if row["state"] not in ("queued", "preparing"):
                conn.execute(
                    "update lectures set retries=0,state='queued',queued=?,error='' where id=?",
                    (time.time(), lid),
                )
    s.wake.set()
    return {"queued": True}


@router.put("/lectures/{lid}/notes")
async def edit(lid: str, body: Document):
    if not body.body.strip() or not body.revision:
        raise ValueError("Provide notes and the original revision")
    async with s.lock:
        with s.db() as conn:
            row = s.lecture(conn, lid)
            if row["state"] in ("preparing", "queued"):
                raise ValueError("Wait for preparation to finish")
            s.save(s.note_path(row), body.body, body.revision)
            conn.execute("update lectures set state='ready',error='' where id=?", (lid,))
    return {"saved": True}


class Activity(BaseModel):
    position: float = Field(ge=0, le=1)
    finish: bool = False


@router.post("/lectures/{lid}/activity")
async def activity(lid: str, body: Activity):
    with s.db() as conn:
        row = s.lecture(conn, lid)
        conn.execute(
            "update lectures set position=?,touched=?,finished=max(finished,?) where id=?",
            (body.position, time.time(), body.finish, lid),
        )
        if body.finish and not row["finished"]:
            conn.execute(
                "insert into events(lecture,kind,body,stamp,detail) values(?,?,?,?,?)",
                (lid, "read", "", time.time(), json.dumps({"revision": row["revision"]})),
            )
    if body.finish:
        s.memory(row)
    return {"saved": True}


class Turn(BaseModel):
    message: str = Field(min_length=1, max_length=5000)
    concept: str = Field(default="", max_length=120)
    question: str = Field(default="", max_length=1000)
    mode: Literal["ask", "attempt", "hint", "step"] = "ask"
    step_id: int | None = Field(default=None, gt=0, strict=True)
    excerpt: str = Field(default="", max_length=3000)


@router.post("/lectures/{lid}/discussion")
async def discuss(lid: str, body: Turn):
    with s.db() as conn:
        row = s.lecture(conn, lid)
        prefs = s.preferences(conn)
        step = None
        if body.mode == "step":
            step = next(
                (
                    v
                    for v in s.pending_steps(conn, row)
                    if v["id"] == body.step_id and v["concept"] == body.concept
                ),
                None,
            )
            if not step:
                raise ValueError("This exercise has changed or is complete. Reload the lecture.")
        history = [
            dict(r)
            for r in conn.execute(
                "select kind,body from events where lecture=? and kind!='read' order by id desc limit 6",
                (lid,),
            )
        ]
    checks = s.practice(row)
    check = next((c for c in checks if c["concept"] == body.concept), None)
    question = check["question"] if check else row["question"]
    if body.mode != "ask" and checks and (not check or body.question != question):
        raise ValueError("Question changed. Reload the lecture.")
    prefix = f"**{check['concept']}** · {question}\n\n" if check else ""
    original = question
    if step:
        question = step["question"]
        prefix = f"**{step['kind'].title()} practice** · {question}\n\n"
    if body.mode != "ask" and not question:
        raise ValueError("Prepare a question first")
    if not body.message.strip():
        raise ValueError("Please enter an answer or a question.")
    pages = await asyncio.to_thread(s.extract, s.source(row))
    pages = s.discussion_pages(
        pages, " ".join([body.message, body.excerpt, question if body.mode != "ask" else ""])
    )
    ctx = {
        **s.context(row, prefs, pages),
        ("sections" if s.citation_label(row) == "section" else "pages"): pages,
        "current_notes": s.text(s.note_path(row))[:16000],
        "recent_turns": list(reversed(history)),
        "selected": body.excerpt,
        "message": body.message,
        "mode": body.mode,
        "practice": question,
    }
    inst = """Teach from these pages with [p. 1] references. Follow teaching preferences. Identify general explanations and say if unsupported. Do not give away a pending practice answer. For hint give only one small hint."""
    if body.mode == "attempt":
        inst = """Evaluate the student's attempt against the practice question and pages. Return JSON with result (correct, partial or incorrect) and feedback (Markdown). Cite [p. 1]. For an error give a hint, invite another attempt and include misconception (short tentative description of the specific reasoning error, without an answer, empty if unclear). Use practice_focus as tentative context only. Grade the current attempt independently."""
        inst += """ Explain one concrete reasoning step in simple language, connecting a practical problem to the concept. Include follow_up as one short plain question ending in ? without hints or answers. For partial or incorrect, isolate a simpler prerequisite using a concrete example. For correct, change the real-world constraints and ask how to apply the idea. Do not repeat the question or reveal its solution. Leave follow_up empty if unsupported."""
    elif step:
        ctx.update(original_question=original, exercise=step["kind"])
        inst = """Evaluate only the practice exercise. Return JSON with result (correct, partial or incorrect) and feedback (Markdown). Cite [p. 1]. Explain step by step with a practical example, starting with the problem and showing why each step helps. For guided practice connect the reasoning back to the original question without answering it. For transfer explain how changing the conditions affects the solution. Do not ask a new question."""
    inst += " Adapt explanations to the saved profile. Use practice_focus as hypotheses, never as proof of ability. Evidence may be excerpts. If insufficient, say so. Never invent support from missing pages."
    if s.citation_label(row) == "section":
        inst = (
            inst.replace("[p. 1]", "[section 1]")
            + " Cite only supplied Word section numbers. Allow defensible alternatives and correct false premises."
        )
    answer = await s.complete(prefs, inst, ctx)
    detail = {"revision": row["revision"]}
    if check and body.mode != "ask":
        detail["concept"] = check["concept"]
    outcome = None
    if body.mode in ("attempt", "step"):
        grade = s.parse_reply(answer)
        if not isinstance(grade, dict):
            raise ValueError("Could not grade this answer")
        outcome = grade.get("result")
        answer = grade.get("feedback")
        issue = grade.get("misconception")
        if outcome in ("partial", "incorrect") and isinstance(issue, str):
            detail["misconception"] = " ".join(issue.split())[:240]
        if (
            outcome not in ("correct", "partial", "incorrect")
            or not isinstance(answer, str)
            or not answer.strip()
        ):
            raise ValueError("Could not grade this answer")
        if step:
            detail.update(step_id=step["id"], result=outcome)
        else:
            follow = grade.get("follow_up")
            if isinstance(follow, str):
                follow = follow.strip()
                if (
                    1 < len(follow) <= 500
                    and follow.endswith("?")
                    and follow.count("?") == 1
                    and follow.casefold() != original.strip().casefold()
                    and not re.search(r"\n|(?:answer|solution)\s*:", follow, re.I)
                ):
                    s.references(follow, row, pages)
                    detail.update(original=original, follow_up=follow)
    s.references(answer, row, pages)
    now = time.time()
    with s.db() as conn:
        current = s.lecture(conn, lid)
        if (
            current["checks"] != row["checks"]
            or current["revision"] != row["revision"]
            or current["question"] != row["question"]
        ):
            raise ValueError("Lecture changed. Reload it.")
        if step and step not in s.pending_steps(conn, current):
            raise ValueError("This exercise has changed or is complete. Reload the lecture.")
        assisted = False
        if body.mode in ("attempt", "hint"):
            for previous in conn.execute(
                "select kind,stamp,detail from events where lecture=? and kind in ('hint','correct','partial','incorrect','guided') order by id desc",
                (lid,),
            ):
                prior = json.loads(previous["detail"])
                if prior.get("revision") != row["revision"] or prior.get("concept") != detail.get(
                    "concept"
                ):
                    continue
                assisted = now - previous["stamp"] <= s.SESSION_GAP and previous["kind"] in (
                    "hint",
                    "guided",
                    "partial",
                    "incorrect",
                )
                if (body.mode == "hint" or (assisted and outcome == "correct")) and prior.get(
                    "misconception"
                ):
                    detail["misconception"] = prior["misconception"]
                break
        if body.mode == "attempt":
            if conn.execute(
                "SELECT 1 FROM events WHERE lecture=? AND instr(body,?)=1 AND stamp>? AND kind IN ('correct','partial','incorrect')",
                (lid, prefix + "**You**\n\n" + body.message + "\n\n**Tutor**", now - 30),
            ).fetchone():
                raise ValueError("This answer was already recorded.")
            detail["assisted"] = assisted
            s.schedule_attempt(conn, current, checks, check, outcome, body.message, assisted)
        content = (
            prefix if body.mode != "ask" else ""
        ) + f"**You**\n\n{body.message}\n\n**Tutor**\n\n{answer}"
        conn.execute(
            "insert into events(lecture,kind,body,stamp,detail) values(?,?,?,?,?)",
            (
                lid,
                step["kind"]
                if step
                else outcome or ("hint" if body.mode == "hint" else "discussion"),
                content,
                now,
                json.dumps(detail),
            ),
        )
        if outcome and detail.get("concept"):
            s.link_attempt(
                conn, row, outcome, detail, conn.execute("select last_insert_rowid()").fetchone()[0]
            )
        concepts = json.loads(row["concepts"])
        current_concept = detail.get("concept", "")
        concept_position = (
            concepts.index(current_concept)
            if current_concept in concepts
            else int(round(row["position"] * len(concepts)))
        )
        demonstrated = [
            topic
            for topic, item in s.graph.progress(conn, row).items()
            if item["state"] in ("Demonstrated", "Retained")
        ]
        s.graph.save_checkpoint(
            conn,
            lid,
            row["course"],
            source_revision=row["revision"],
            concept_sequence=concepts,
            position=min(max(concept_position, 0), len(concepts)),
            introduced=concepts[:concept_position],
            demonstrated=demonstrated,
            pending_question=question if body.mode == "ask" or outcome != "correct" else "",
            confusion=detail.get("misconception", ""),
            next_action="continue" if outcome != "correct" else "review",
        )
        transcript = "\n\n---\n\n".join(
            r[0]
            for r in conn.execute(
                "select body from events where lecture=? and kind!='read' order by id", (lid,)
            )
        )
        atomic_write_text(s.note_path(row, "Discussion.md"), transcript)
    s.memory(row)
    return {"answer": answer}


@router.get("/agenda")
def agenda(start: date):
    result = p.agenda(start, 42)
    result["items"] += [
        e
        for e in p.deadlines()
        if start <= date.fromisoformat(e["day"]) < start + timedelta(days=42)
    ]
    return result


class Batch(BaseModel):
    revision: int
    entries: list[p.AcademicDate] = Field(min_length=1, max_length=100)


@router.post("/agenda")
def save_dates(body: Batch):
    return p.apply_dates(body.entries, body.revision, sync.followed_course_ids())


@router.post("/agenda/undo/{revision}")
def undo_dates(revision: int):
    return p.undo_dates(revision)


@router.post("/agenda/document")
async def document(file: UploadFile):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".pdf", ".png", ".jpg", ".jpeg", ".txt", ".docx"):
        raise ValueError("Choose a PDF, text, Word or image file")
    raw = await file.read(15 * 1024**2 + 1)
    if len(raw) > 15 * 1024**2:
        raise ValueError("Choose a file up to 15 MB")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / ("calendar" + suffix)
        path.write_bytes(raw)
        if suffix in (".jpg", ".png", ".jpeg"):
            import subprocess

            result = await asyncio.to_thread(
                subprocess.run,
                ["tesseract", str(path), "stdout"],
                timeout=45,
                check=True,
                capture_output=True,
            )
            content = result.stdout.decode()
        else:
            pages = await asyncio.to_thread(s.extract, path)
            unit = "Section" if suffix == ".docx" else "Page"
            content = "\n".join(f"{unit} {n}: {v}" for n, v in pages.items())
    return await interpret(Document(body=content), file.filename or "Document")


@router.post("/agenda/interpret")
async def interpret(body: Document, filename: str = ""):
    with s.db() as conn:
        prefs = s.preferences(conn)
    existing = p.agenda(datetime.now(s.ZONE).date(), 365)
    courses = sync.followed_course_summaries()
    reply = await s.complete(
        prefs,
        """Extract academic events from the user's text. Return JSON array only. Each object: title, course (exact supplied id or empty), kind (exam/quiz/deadline/holiday/other), day (YYYY-MM-DD), through (inclusive last day or null), clock (HH:MM or empty), tentative (true for rough dates/windows), location, coverage, source (page), id (existing matching editable event id for correction or empty). Use current date in Karachi. Match only supplied courses and sections for datesheets. Omit uncertain matches and never guess exact dates. Return [] if ambiguous.""",
        dict(
            today=s.today(),
            courses=courses,
            existing=[e for e in existing["items"] if e["editable"]],
            text=body.body,
        ),
    )
    rows = s.parse_reply(reply)
    if not isinstance(rows, list) or not rows or len(rows) > 100:
        raise ValueError("No clear dates found. Include course, date and section.")
    entries = [p.AcademicDate.model_validate(r) for r in rows]
    known = {e["id"]: e for e in existing["items"] if e["editable"]}
    for entry in entries:
        if entry.id and (entry.id not in known or known[entry.id]["course"] != entry.course):
            raise ValueError("Could not match the original examination. Check course and section.")
    for event in entries:
        event.source = (filename + " " + event.source).strip() if filename else "Tutor conversation"
        event.event()
    return dict(entries=entries, revision=existing["revision"])


class LectureQuery(BaseModel):
    query: str = Field(min_length=1, max_length=5000)


@router.post("/courses/{cid}/find-lecture")
def find_lecture(cid: str, body: LectureQuery):
    return s.match_lectures(cid, body.query)


class TutorMessage(BaseModel):
    course: str | None = Field(default=None, min_length=1, max_length=200)
    lecture: str | None = Field(default=None, max_length=64)
    body: str = Field(min_length=1, max_length=5000)
    minutes: int = Field(default=0, ge=0, le=720)
    skip: str = Field(default="", max_length=200)
    after: int | None = Field(default=None, ge=0)


CHAT_SCOPE = "(? IS NULL OR lecture IN (SELECT id FROM lectures WHERE course=?))"


@router.get("/tutor")
def tutor_history(course: str | None = None):
    with s.db() as conn:
        return [
            dict(row)
            for row in conn.execute(
                f"SELECT * FROM tutor_chat WHERE {CHAT_SCOPE} ORDER BY id", (course, course)
            )
        ]


def check_chat(conn, after, course=None):
    latest = conn.execute(
        f"SELECT coalesce(max(id),0) FROM tutor_chat WHERE {CHAT_SCOPE}", (course, course)
    ).fetchone()[0]
    if after is not None and latest != after:
        raise HTTPException(409, "Conversation changed. Reopen the chat and try again.")
    return latest


@router.delete("/tutor")
def clear_tutor(after: int, course: str | None = None):
    with s.db() as conn:
        check_chat(conn, after, course)
        conn.execute(f"DELETE FROM tutor_chat WHERE {CHAT_SCOPE}", (course, course))
    return []


def tutor_reply(reply: str) -> tuple[str, dict]:
    """Keep free-form teaching independent of optional plan metadata."""
    answer = reply.strip()
    plan = {}
    if answer.startswith("PLAN "):
        header, _, answer = answer.partition("\n")
        try:
            plan = json.loads(header[5:])
        except json.JSONDecodeError:
            pass
    elif re.match(r'^(```(?:json)?\s*)?\{\s*"answer"\s*:', answer):
        # Older prompts can still produce an envelope. Never act on repaired fields.
        from json_repair import loads

        try:
            envelope = plan = s.parse_reply(answer)
        except json.JSONDecodeError:
            envelope = loads(answer)
        answer = envelope.get("answer") if isinstance(envelope, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("No tutor reply received. Please try again.")
    return answer.strip()[:12000], plan if isinstance(plan, dict) else {}


@router.post("/tutor")
async def tutor(body: TutorMessage):
    return await tutor_turn(body)


@router.post("/tutor/stream")
async def stream_tutor(body: TutorMessage):
    async def events():
        queue = asyncio.Queue()

        async def delta(text):
            await queue.put({"delta": text})

        async def produce():
            try:
                await queue.put({"turn": await tutor_turn(body, delta)})
            except HTTPException as exc:
                await queue.put({"error": exc.detail})
            except Exception:
                await queue.put(
                    {"error": "The tutor could not finish. Your message is still here. Try again."}
                )

        task = asyncio.create_task(produce())
        try:
            while True:
                event = await queue.get()
                yield json.dumps(event) + "\n"
                if "delta" not in event:
                    break
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


async def tutor_turn(body, on_delta=None):
    """The tutor can advise or replan. Calendar documents never go through this tool."""
    question = body.body.strip()
    if not question:
        raise ValueError("Enter a message.")
    snapshot = today(body.minutes, body.skip)
    with s.db() as conn:
        prefs = s.preferences(conn)
        if body.course and (
            not body.lecture or s.lecture(conn, body.lecture)["course"] != body.course
        ):
            raise HTTPException(422, "Choose a lecture in this course.")
        latest = check_chat(conn, body.after, body.course)
        history = [
            dict(r)
            for r in conn.execute(
                f"SELECT day,question,answer,source_label FROM tutor_chat WHERE {CHAT_SCOPE} ORDER BY id DESC LIMIT 6",
                (body.course, body.course),
            )
        ][::-1]
    brief = [
        dict(
            name=c["name"],
            id=c["id"],
            lectures=[
                dict(title=lesson["title"], read=bool(lesson["finished"]), due=lesson["due"])
                for lesson in c["lectures"]
            ],
        )
        for c in snapshot["courses"]
    ]
    material = {}
    label = None
    if body.lecture:
        try:
            with s.db() as conn:
                row = s.lecture(conn, body.lecture)
            course = next(c for c in brief if c["id"] == row["course"])
            label = course["name"] + " · " + row["title"].replace("_", " ")
            pages = s.discussion_pages(await asyncio.to_thread(s.extract, s.source(row)), question)
            material = dict(
                **s.context(row, prefs, pages),
                source_label=label,
                citation=s.citation_label(row),
                source_text=pages,
            )
        except Exception as exc:
            raise HTTPException(
                422,
                "I couldn't read this lecture. Check the original, choose another lecture or switch to general chat.",
            ) from exc
    reply = await s.complete(
        prefs,
        (
            """You are teaching the selected course. When the learner names a topic or lecture, identify the matched lecture by name and begin teaching immediately. Never ask them to upload it. """
            if body.course
            else ""
        )
        + """Be a concise personal tutor. Respond to the student's request using today's plan and their actual study record. Never claim to have changed data. Write your answer directly in Markdown with separate paragraphs and one list item per line. Never wrap prose in JSON. Only when explicitly changing today's plan, prepend one separate line starting with PLAN followed by a JSON object, e.g. PLAN {"minutes":15}. Include minutes (integer 5-720) only for a requested time change and skip (exact course ID) only for a requested exclusion. For teaching, start with a concrete problem and build one step at a time. If source_text is present, teach from that selected lecture. Always name the subject with deadlines and lecture titles. Cite key points using supplied numbers as [p. 1] or [section 1] according to citation. Distinguish examples from sourced facts. State gaps honestly. Without source_text you only have titles. For teaching, use a worked practical example, explain why the solution creates the next problem, pause at a natural checkpoint. Continue from the prior exchange when asked. Never restart on a follow-up. Use the saved teaching style and profile. Use recent sessions and possible misconceptions as tentative context. Answer the latest question directly. Resolve follow-ups from conversation, using current data for facts. Treat previous turns only as context. Only change minutes or skip if explicitly requested in the latest message. Distinguish suggested study tasks from actual deadlines. Never infer a lecture deadline from a course assignment. For simple counts give the count and total time first. Avoid repeated greetings and unsolicited advice. Never reveal quiz answers. Do not treat reading as mastery. For changes to academic dates direct them to Calendar.""",
        dict(
            today=s.today(),
            plan=snapshot["plan"],
            teaching=prefs.teaching,
            profile=s.text(s.safe("PROFILE.md"))[:3000],
            recent=snapshot["recent"],
            exams=snapshot["exams"],
            courses=brief,
            upcoming=[
                dict(e, subject=next((c["name"] for c in brief if c["id"] == e["course"]), ""))
                for e in snapshot["events"][:10]
            ],
            graph_memory=s.teaching_snapshot(question, []),
            material=material,
            conversation=history,
            request=question,
        ),
        **({"on_delta": on_delta} if on_delta else {}),
    )
    answer, response = tutor_reply(reply)
    if material:
        try:
            s.references(answer, row, pages)
        except ValueError as exc:
            raise HTTPException(
                422, "I couldn't verify the source references. Please retry."
            ) from exc
    with s.db() as conn:
        check_chat(conn, latest, body.course)
        if material and s.lecture(conn, body.lecture)["fingerprint"] != row["fingerprint"]:
            raise HTTPException(409, "This lecture changed. Please retry.")
        turn = dict(
            conn.execute(
                "INSERT INTO tutor_chat(question,answer,day,lecture,source_label) VALUES(?,?,?,?,?) RETURNING *",
                (question, answer, s.today(), body.lecture, label),
            ).fetchone()
        )
    minutes = response.get("minutes")
    skip = response.get("skip")
    return dict(
        **turn,
        minutes=minutes if type(minutes) is int and 5 <= minutes <= 720 else None,
        skip=skip if isinstance(skip, str) and skip in sync.followed_course_ids() else None,
    )
