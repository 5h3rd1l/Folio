"""Sort a course's downloaded files into category folders.

The task model reads each file's Classroom context (the post it came from, how
it was posted, its name, type and size) and picks a folder. Keyword rules take
over when no model answers, so sorting never blocks a sync.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import re

logger = logging.getLogger(__name__)

BOOKS = "Books"
SLIDES = "Lecture Slides"
LABS = "Lab Manuals"
LAB_RESOURCES = "Lab Resources"
ASSESSMENTS = "Quizzes & Assignments"
SCHEME = "Scheme of Studies"
EXTRAS = "Extras"
CATEGORIES = (LABS, LAB_RESOURCES, BOOKS, SLIDES, ASSESSMENTS, SCHEME, EXTRAS)

_BATCH = 40
_SYSTEM = (
    "You file a university student's course materials. For each file pick exactly one "
    "folder:\n"
    f"- {BOOKS}: textbooks, reference books, book chapters or long readings.\n"
    f"- {SLIDES}: lecture slides and lecture notes/handouts that teach the course topics.\n"
    f"- {LABS}: lab manuals, numbered practical handouts and laboratory instructions, "
    "including those attached to coursework.\n"
    f"- {LAB_RESOURCES}: lab report templates, activity sheets and supporting lab files.\n"
    f"- {ASSESSMENTS}: quizzes, assignments, exams, past papers, their "
    "solutions and rubrics.\n"
    f"- {SCHEME}: course outline, syllabus, scheme of studies, course description form, "
    "CLOs, grading policy, course plan or schedule.\n"
    f"- {EXTRAS}: anything else (forms, notices, sample code, misc readings).\n"
    "A file named after a course topic (e.g. 'Double integrals') is lecture material "
    "unless it is clearly graded work or a book. Coursework posts and due dates point "
    "to graded work; many pages point to a book. "
    'Answer with JSON only: {"1": "<folder>", "2": "<folder>", ...}.'
)


@dataclass
class CourseFile:
    path: Path
    title: str = ""
    post_title: str = ""
    source: str = ""  # materials | coursework | announcements
    due_date: str = ""


def _pages(path: Path) -> int | None:
    if path.suffix.lower() != ".pdf":
        return None
    try:
        import pymupdf

        with pymupdf.open(path) as document:
            return document.page_count
    except Exception:
        return None


def _describe(index: int, item: CourseFile) -> str:
    parts = [f'{index}. file "{item.path.name}"']
    if item.post_title:
        parts.append(f'posted as "{item.post_title}"')
    if item.source:
        parts.append(f"in {item.source}")
    if item.due_date:
        parts.append(f"due {item.due_date}")
    pages = _pages(item.path)
    if pages:
        parts.append(f"{pages} pages")
    return ", ".join(parts)


_RULES = (
    (
        SCHEME,
        re.compile(
            r"outline|syllab|scheme|course (description|plan|policy)|\bcdf\b|\bclos?\b", re.I
        ),
    ),
    (
        ASSESSMENTS,
        re.compile(
            r"quiz|assign|\blab ?task|exam|mid ?term|final|paper|solution|rubric|\bq\d|\ba\d\b",
            re.I,
        ),
    ),
    (BOOKS, re.compile(r"\bbook|textbook|edition|\bed\.|handbook", re.I)),
    (SLIDES, re.compile(r"\blec|slide|\bweek|chapter|\bch ?\d|\btopic|\bunit", re.I)),
)


def lab_order(name: str) -> tuple[int, str]:
    """Order by lab number even when course prefixes and separators differ."""
    match = re.search(
        r"\blab(?:oratory)? *(?:manual|no)? *(\d+)\b", re.sub(r"[_ .-]+", " ", name.casefold())
    )
    return (int(match[1]) if match else 0, name.casefold())


def lab_category(path: Path, course_name: str = "") -> str | None:
    """Recognize legacy downloads and new files using the same filename rules."""
    if path.suffix.lower() not in {".pdf", ".docx", ".doc", ".odt", ".rtf", ".pptx", ".ppt"}:
        return None
    name = re.sub(r"[_ .-]+", " ", path.stem.casefold())
    if re.search(r"\b(?:quiz|assignment|rubric|exam|solution|submission)s?\b", name):
        return None
    if re.search(r"\blab(?:oratory)? ?(?:manuals?|handouts?|guides?|instructions?)\b", name):
        return LABS
    if re.search(r"\blab(?:oratory)? ?(?:no ?)?[0-9]{1,3}\b", name) and not re.search(
        r"report|template|slides?|presentation", name
    ):
        return LABS
    if re.search(r"\blab(?:oratory)?\b", course_name, re.I) and re.search(
        r"report ?template|\bactivities[0-9]*\b|\bactivity sheet", name
    ):
        return LAB_RESOURCES
    return None


def guess_category(item: CourseFile) -> str:
    """Keyword fallback when no model is available."""
    if lab := lab_category(item.path):
        return lab
    text = f"{item.post_title} {item.title} {item.path.stem}"
    for category, pattern in _RULES:
        if pattern.search(text):
            return category
    if item.source == "coursework":
        return ASSESSMENTS
    if item.path.suffix.lower() in {".ppt", ".pptx", ".key", ".odp"}:
        return SLIDES
    if (_pages(item.path) or 0) >= 120:
        return BOOKS
    return EXTRAS


async def _ask_model(items: list[CourseFile], course_name: str) -> dict[int, str]:
    from deeptutor.services.llm import complete
    from deeptutor.services.model_selection.tasks import TaskKind, task_llm_scope

    listing = "\n".join(_describe(i, item) for i, item in enumerate(items, 1))
    prompt = f"Course: {course_name}\nFiles:\n{listing}"
    with task_llm_scope(TaskKind.CLASSROOM_SORT):
        reply = await complete(prompt, system_prompt=_SYSTEM)
    from json_repair import repair_json

    text = reply[reply.find("{") : reply.rfind("}") + 1] if "{" in reply else reply
    parsed = json.loads(repair_json(text) or "{}")
    if not isinstance(parsed, dict):
        return {}
    by_name = {c.casefold(): c for c in CATEGORIES}
    return {
        int(k): by_name[str(v).strip().casefold()]
        for k, v in parsed.items()
        if str(k).strip().isdigit() and str(v).strip().casefold() in by_name
    }


async def categorize(items: list[CourseFile], course_name: str) -> list[str]:
    """One category per item, by the task model where it answers."""
    result: list[str] = []
    for start in range(0, len(items), _BATCH):
        batch = items[start : start + _BATCH]
        try:
            answer = await _ask_model(batch, course_name)
        except Exception as exc:
            logger.warning("Sorting %s by keywords: model unavailable (%s)", course_name, exc)
            answer = {}
        result += [
            lab_category(item.path, course_name) or answer.get(i) or guess_category(item)
            for i, item in enumerate(batch, 1)
        ]
    return result


def destination(folder: Path, category: str, source: Path) -> Path:
    """Choose a destination for *source* in ``folder/category`` without overwriting anything."""
    target_dir = folder / category
    if not target_dir.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Invalid Classroom category")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    counter = 2
    while target.exists():
        target = target_dir / f"{source.stem} ({counter}){source.suffix}"
        counter += 1
    return target
