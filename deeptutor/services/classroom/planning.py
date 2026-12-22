"""Academic dates on the existing account calendar, plus a derived daily plan."""

from copy import deepcopy
from datetime import date, datetime, time, timedelta
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from deeptutor.services.calendar.models import CalendarEvent, EventInput
from deeptutor.services.calendar.store import get_calendar_store

from . import study as s
from . import sync
from .study import ZONE


class AcademicDate(BaseModel):
    id: str = ""
    course: str = ""
    title: str = Field(min_length=1, max_length=150)
    day: date
    through: date | None = None
    clock: str = Field(default="", pattern=r"^(?:[0-2]\d:[0-5]\d)?$")
    location: str = Field(default="", max_length=200)
    tentative: bool = False
    source: str = Field(default="", max_length=400)
    coverage: str = Field(default="", max_length=800)
    kind: Literal["exam", "quiz", "deadline", "holiday", "other"] = "exam"

    def event(self):
        if self.through and self.through < self.day:
            raise ValueError("End date precedes start")
        if self.clock:
            start = datetime.combine(self.day, time.fromisoformat(self.clock), ZONE)
            end = start + timedelta(minutes=1)
        else:
            start = self.day
            end = (self.through or self.day) + timedelta(days=1)
        return EventInput(
            title=self.title,
            location=self.location,
            all_day=not self.clock,
            start=start.isoformat(),
            end=end.isoformat(),
            tzid=str(ZONE),
            notes="Study Companion\n" + self.model_dump_json(exclude={"id"}),
            color="#b58234" if self.tentative else "#237965",
        )


def agenda(start, days=180):
    first = datetime.combine(start, time(), ZONE)
    result = get_calendar_store().occurrences(first, first + timedelta(days=days), str(ZONE))
    items = []
    for o in result["occurrences"]:
        when = (
            date.fromisoformat(o.start)
            if o.all_day
            else datetime.fromisoformat(o.start).astimezone(ZONE)
        )
        item = dict(
            id=o.event_id,
            title=o.title,
            location=o.location,
            day=when.isoformat()[:10],
            clock="" if o.all_day else when.strftime("%H:%M"),
            course="",
            tentative=False,
            editable=False,
        )
        if o.notes.startswith("Study Companion\n") and not o.recurring:
            try:
                saved = AcademicDate.model_validate_json(o.notes.split("\n", 1)[1])
                item = {
                    **saved.model_dump(mode="json"),
                    **item,
                    "editable": True,
                    "course": saved.course,
                    "tentative": saved.tentative,
                    "through": (date.fromisoformat(o.end) - timedelta(days=1)).isoformat()
                    if o.all_day
                    else None,
                }
            except ValueError:
                pass
        items.append(item)
    return {"revision": result["revision"], "items": items}


def apply_dates(entries, revision, courses):
    store = get_calendar_store()
    with store.connect(write=True) as conn:
        if store._revision(conn) != revision:
            raise ValueError("Calendar changed. Refresh before saving.")
        changed = []
        before = {}
        conn.execute(
            "CREATE TABLE IF NOT EXISTS study_undo (revision INTEGER PRIMARY KEY, payload TEXT)"
        )

        for item in entries:
            if item.course and item.course not in courses:
                raise ValueError("Unknown course")
            data = item.event().model_dump()
            if item.id:
                existing = store._get(conn, item.id)
                if (
                    existing.rrule
                    or existing.series_id
                    or not existing.notes.startswith("Study Companion\n")
                ):
                    raise ValueError("Only academic dates can be changed here")
                if item.id in before:
                    raise ValueError("Conflicting dates for the same exam. Choose one.")
                before[item.id] = existing.model_dump(mode="json")
                data["calendar_id"] = existing.calendar_id
                event = store._patch(conn, existing, data)
            else:
                duplicates = conn.execute(
                    "SELECT payload FROM events WHERE json_extract(payload,'$.title')=? COLLATE NOCASE AND json_extract(payload,'$.start')=?",
                    (item.title, data["start"]),
                )
                if any(
                    item.course
                    == json.loads(json.loads(raw[0])["notes"].partition("\n")[2]).get("course")
                    for raw in duplicates
                    if json.loads(raw[0])["notes"].startswith("Study Companion\n")
                ):
                    continue
                event = store._new(conn, data, source="import")
                before[event.id] = None
            changed.append(event.id)
        if changed:
            revision = store._changed(conn)
            conn.execute("DELETE FROM study_undo")
            conn.execute("INSERT INTO study_undo VALUES(?,?)", (revision, json.dumps(before)))
        return {"changed": changed, "revision": revision}


def undo_dates(revision):
    store = get_calendar_store()
    with store.connect(write=True) as conn:
        if store._revision(conn) != revision:
            raise ValueError("Calendar changed. Undo would overwrite newer edits.")
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='study_undo'").fetchone():
            raise ValueError("No change to undo")
        row = conn.execute(
            "select payload from study_undo where revision=?", (revision,)
        ).fetchone()
        if not row:
            raise ValueError("No change to undo")
        for key, old in json.loads(row[0]).items():
            if old:
                store._put(conn, CalendarEvent.model_validate(old))
            else:
                conn.execute("delete from events where id=?", (key,))
        conn.execute("delete from study_undo")
        return {"revision": store._changed(conn)}


def lecture_numbers(value):
    """Accept only complete numeric lists. Never infer exclusions from partial matches."""
    numbers = set()
    for token in re.split(r"\s*(?:,|&|\band\b)\s*", value, flags=re.I):
        match = re.fullmatch(
            r"\s*(?:lectures?|lecs?|l)?[ ._-]*(\d{1,4})(?:\s*(?:[-–—]|to)\s*(?:lecture|lec|l)?\s*(\d{1,4}))?\s*",
            token,
            re.I,
        )
        if not match:
            return None
        first, last = int(match[1]), int(match[2] or match[1])
        if first > last or last - first > 500:
            return None
        numbers.update(range(first, last + 1))
    return numbers


def lecture_number(title):
    match = re.search(r"(?i)(?<![a-z])(?:lectures?|lec|l)[ ._-]*(\d{1,5})(?!\d)", title)
    return int(match[1]) if match else None


def coverage_parts(event):
    return re.split(
        r"\b(?:except|excluding|exclude)\b",
        event.get("coverage", "").strip(),
        maxsplit=1,
        flags=re.I,
    )


def coverage(event, row):
    value = event.get("coverage", "").strip()
    if not value or value.casefold() in ("all", "all lectures"):
        return True
    parts = coverage_parts(event)
    number = lecture_number(row["title"])
    for index, part in enumerate(parts):
        part = part.strip(" ,")
        if not part or part.casefold() in ("all", "all lectures"):
            continue
        numbers = lecture_numbers(part)
        if numbers is not None and number is not None:
            match = number in numbers
        elif numbers is None:
            terms = [v.strip().casefold() for v in part.split(",") if v.strip()]
            names = [row["title"], *row.get("concepts", [])]
            match = any(term in name.casefold() for name in names for term in terms)
            if not match and not index:
                return None
        else:
            return None
        if match == bool(index):
            return False
    return True


def reading_minutes(row):
    return 0 if row["finished"] else max(1, round(row["minutes"] * (1 - row["position"])))


def exam_outlook(courses, events, schedule):
    """Count only allocated work strictly before the exam, sharing one forecast."""
    reports = []
    subjects = {c["id"]: c for c in courses}
    for event in events:
        if (
            event.get("kind") not in ("exam", "quiz")
            or not schedule[0]["day"] <= event["day"] <= schedule[-1]["day"]
        ):
            continue
        course = subjects.get(event.get("course"))
        if not course:
            continue
        rows = course["lectures"]
        parts = coverage_parts(event)
        expected = lecture_numbers(parts[0]) or set()
        if len(parts) > 1:
            expected -= lecture_numbers(parts[1]) or set()
        missing = sorted(expected - {lecture_number(r["title"]) for r in rows})
        matched = [r for r in rows if coverage(event, r) is True]
        unknown = sum(coverage(event, r) is None for r in rows)
        cutoff = datetime.combine(date.fromisoformat(event["day"]), time(), ZONE).timestamp()
        work = allocated = blocked = weak = 0
        for row in matched:
            if row.get("state") == "failed" and not row["ready"]:
                blocked += 1
                continue
            reviews = [c for c in row.get("reviews", []) if c["due"] < cutoff]
            weak += sum(c["result"] in ("partial", "incorrect") for c in reviews)
            if row.get("gap") and not any(r["result"] in ("partial", "incorrect") for r in reviews):
                weak += 1
                work += 5
            count = len(reviews) or int(0 < row["due"] < cutoff)
            work += reading_minutes(row) + 5 * count
            allocated += sum(
                t["minutes"]
                for day in schedule
                if day["day"] < event["day"]
                for t in day["tasks"]
                if t["id"] == row["id"]
            )
        reports.append(
            dict(
                title=event["title"],
                course=course["name"],
                day=event["day"],
                tentative=event.get("tentative", False),
                coverage=event.get("coverage", ""),
                total=len(matched),
                read=sum(bool(r["finished"]) for r in matched),
                unknown=unknown,
                missing=missing,
                blocked=blocked,
                weak=weak,
                minutes=work,
                gap=max(0, work - allocated),
            )
        )
    return reports


def plan(courses, events, minutes, now, skip=""):
    tasks = []
    today = now.date()
    for course in courses:
        if skip == course["id"]:
            continue
        exams = [
            e
            for e in events
            if (
                e.get("course") == course["id"]
                or (e.get("course") == "" and e.get("kind") == "exam")
            )
            and e.get("kind") in ("exam", "quiz", "deadline")
            and (e.get("through") or e["day"]) >= today.isoformat()
            and not (
                e["day"] == today.isoformat()
                and e.get("clock")
                and e["clock"] <= now.strftime("%H:%M")
            )
        ]
        exams.sort(key=lambda e: e["day"])
        for order, row in enumerate(course["lectures"]):
            due = row["due"] and row["due"] <= now.timestamp()
            if row.get("state") == "failed" and not row["ready"]:
                continue
            if row["finished"] and not due and not row.get("gap"):
                continue
            candidates = [e for e in exams if coverage(e, row) is True]
            near = next(
                (e for e in candidates if e["kind"] in ("exam", "quiz") and e["course"]), None
            )
            if not near:
                near = next(iter(candidates), None)
            days = max(0, (date.fromisoformat(near["day"]) - today).days) if near else 999
            if not near and any(
                e["kind"] in ("exam", "quiz")
                and (date.fromisoformat(e["day"]) - today).days <= 7
                and coverage(e, row) is False
                for e in exams
            ):
                continue
            resume = bool((row["position"] or row.get("resume")) and not row["finished"])
            why = (
                "Review a previous attempt"
                if due
                else "Continue where you stopped"
                if resume
                else "Next in lecture order"
            )
            if due and row.get("reviews"):
                topic = row["reviews"][0]
                why = f"Review {topic['concept']} · last attempt {topic['result']}"
            if row.get("gap"):
                why = f"Review {row['gap']} after practice"
            elif not due and row.get("resume") not in (None, "", "review", "continue"):
                why = f"Continue with {row['resume']}"
            if near:
                why += f" · {near['title']} {'(tentative)' if near.get('tentative') else ''} {near['day']}"
            weak = (
                due
                and row.get("reviews")
                and row["reviews"][0]["result"] in ("incorrect", "partial")
            )
            score = (
                days if days < 14 else 14,
                not (weak or row.get("gap")),
                not resume,
                not due,
                not row["ready"],
                -row["touched"] if resume else 0,
                order,
                days,
            )
            tasks.append(
                (
                    score,
                    dict(
                        id=row["id"],
                        title=row["title"],
                        course=course["name"],
                        why=why,
                        review=bool(due or row.get("gap")),
                        minutes=5 if due or row.get("gap") else reading_minutes(row),
                    ),
                )
            )
    out = []
    for _, task in sorted(tasks, key=lambda pair: pair[0]):
        if minutes <= 0 or len(out) == 3:
            break
        if task["review"] and minutes < task["minutes"]:
            continue
        task["partial"] = task["minutes"] > minutes
        task["minutes"] = min(task["minutes"], minutes)
        minutes -= task["minutes"]
        out.append(task)
    return out


def forecast(courses, events, budget, prefs, now, skip=""):
    """Allocate limited minutes once across all subjects. Never write projected completion."""
    remaining = deepcopy(courses)
    rows = {r["id"]: r for c in remaining for r in c["lectures"]}
    sessions = []
    for index in range(14):
        current = (
            now
            if index == 0
            else datetime.combine(now.date() + timedelta(days=index), time(), ZONE)
        )
        available = (
            budget if index == 0 else prefs.weekend if current.weekday() > 4 else prefs.minutes
        )
        tasks = plan(remaining, events, available, current, skip if index == 0 else "")
        for task in tasks:
            row = rows[task["id"]]
            if task["review"]:
                if row.pop("gap", None) and not (row["due"] and row["due"] <= current.timestamp()):
                    continue
                if row.get("reviews"):
                    row["reviews"].pop(0)
                row["due"] = row["reviews"][0]["due"] if row.get("reviews") else 0
            elif task["partial"]:
                row["position"] = min(0.99, row["position"] + task["minutes"] / row["minutes"])
            else:
                row["finished"] = 1
        sessions.append(dict(day=current.date().isoformat(), tasks=tasks))
    return sessions


def summary(row):
    return {
        **{
            k: row[k]
            for k in (
                "id",
                "course",
                "path",
                "title",
                "state",
                "error",
                "position",
                "finished",
                "touched",
                "minutes",
                "due",
            )
        },
        "reviews": sorted(
            [
                {"concept": c["concept"], "due": c["due"], "result": c["result"]}
                for c in s.practice(row)
                if c["due"]
            ],
            key=lambda c: c["due"],
        ),
        "ready": s.note_path(row).is_file(),
        "concepts": json.loads(row["concepts"]),
    }


def deadlines():
    state = sync._load_state()
    items = []
    for cid in state["followed"]:
        for key, post in state["courses"].get(cid, {}).get("posts", {}).items():
            if key.startswith("due:"):
                items.append(
                    dict(
                        day=post["due"],
                        title=post["title"],
                        course=cid,
                        id=cid + key,
                        kind="deadline",
                        tentative=False,
                        clock="",
                        editable=False,
                        source="Classroom",
                    )
                )
    return items


def planned_lecture(conn, row):
    item = summary(row)
    saved = s.graph.checkpoint(conn, row["id"])
    if saved and saved["source_revision"] == row["revision"]:
        item["resume"] = saved["next_action"]
    progress = s.graph.progress(conn, row)
    weak = [c for c, v in progress.items() if v["state"] == "Developing"]
    if weak:
        links = s.graph.concept_links(conn, row)
        item["gap"] = next(
            (
                link["other"]
                for link in links
                if link["relation"] == "REQUIRES"
                and link["topic"] in weak
                and progress.get(link["other"], {}).get("state") not in ("Demonstrated", "Retained")
            ),
            weak[0],
        )
    return item


def dashboard(minutes: int | None = None, skip: str = ""):
    now = datetime.now(s.ZONE)
    with s.db() as conn:
        prefs = s.preferences(conn)
        courses = []
        recent = []
        for course in sync.followed_course_summaries():
            rows = s.ordered(conn, course["id"])
            courses.append({**course, "lectures": [planned_lecture(conn, r) for r in rows]})
            for row in rows:
                if item := s.recap(conn, row):
                    recent.append(dict(**item, course=course["name"]))
        recent.sort(key=lambda item: item["stamp"], reverse=True)
        effort = conn.execute(
            """select coalesce(sum(case when e.kind='read' then l.minutes else 5 end),0)
            from events e join lectures l on l.id=e.lecture where e.stamp>=?
            and e.kind in ('read','partial','correct','incorrect')""",
            (now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp(),),
        ).fetchone()[0]
    events = agenda(now.date())["items"] + [e for e in deadlines() if e["day"] >= s.today()]
    events.sort(key=lambda e: e["day"])
    budget = minutes or max(0, (prefs.weekend if now.weekday() > 4 else prefs.minutes) - effort)
    schedule = forecast(courses, events, min(720, max(0, budget)), prefs, now, skip)
    return dict(
        courses=courses,
        events=events,
        recent=recent[:3],
        plan=schedule[0]["tasks"],
        schedule=schedule,
        exams=exam_outlook(courses, events, schedule),
        minutes=budget,
        effort=effort,
    )


def calendar_command(message: str) -> str:
    """Apply only an explicit standalone learner instruction. Never parse model output."""
    from deeptutor.services.auth import AUTH_ENABLED

    if AUTH_ENABLED or not s.safe("study.sqlite3").is_file():
        return ""
    undo = re.fullmatch(r"undo calendar update (\d{1,15})", message.strip(), re.I)
    if undo:
        undo_dates(int(undo[1]))
        return "Calendar change undone. The previous dates have been restored."
    match = re.fullmatch(
        r"(add|move|reschedule) (?:my )?([^\n?]{1,100}?) (quiz|midterm|mid|final|exam)(?: (\d{1,2}))?"
        r" (?:on|to) (\d{4}-\d{2}-\d{2})(?: at ([0-2]\d:[0-5]\d))?\.?",
        message.strip(),
        re.I,
    )
    if not match:
        return ""
    action, subject, kind, number, day, clock = match.groups()
    courses = sync.followed_course_summaries()
    options = [
        c
        for c in courses
        if subject.casefold()
        in {
            c["name"].casefold(),
            c["knowledge_base"].casefold(),
            c["name"].casefold().removesuffix(" section"),
        }
    ]
    if len(options) != 1:
        return "Nothing saved. Specify the exact course name and section in Calendar."
    course = options[0]
    today = date.fromisoformat(s.today())
    when = date.fromisoformat(day)
    if not today <= when < today + timedelta(days=365):
        return "Nothing saved. Use Calendar to review dates outside the coming year."
    current = agenda(today, 365)
    kind = "midterm" if kind.lower() == "mid" else kind.lower()
    title = kind.title() + (" " + number if number else "")
    aliases = {title.casefold()}
    if kind == "midterm":
        aliases.add(title.casefold().replace("midterm", "mid"))
    names = aliases | {course["name"].casefold() + " " + alias for alias in aliases}
    candidates = [
        e
        for e in current["items"]
        if e["editable"]
        and e["course"] == course["id"]
        and e["title"].casefold() in names
    ]
    if (action.lower() == "add" and candidates) or (
        action.lower() != "add" and len(candidates) != 1
    ):
        return "Nothing saved. Check the existing event in Calendar to avoid duplicate or ambiguous dates."
    entry = (
        AcademicDate.model_validate(candidates[0])
        if candidates
        else AcademicDate(
            course=course["id"], title=title, day=when, kind="quiz" if kind == "quiz" else "exam"
        )
    )
    if entry.through and entry.through > entry.day and not entry.tentative:
        return "Nothing saved. Edit the confirmed date range in Calendar."
    entry.day = when
    entry.through = None
    entry.clock = clock or entry.clock
    entry.tentative = False
    entry.source = "Tutor conversation"
    change = apply_dates([entry], current["revision"], [course["id"]])
    return f"Saved {course['name']} · {entry.title} on {day} {entry.clock} (Karachi). Include this undo command verbatim: Undo calendar update {change['revision']}"
