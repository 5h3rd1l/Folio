"""Connect personal native chat to the reader's evidence and scheduler."""

import json
import re
import time

from . import graph, study


def lesson_context(conn, row, prior, turn, message):
    concepts = json.loads(row["concepts"])
    saved = graph.checkpoint(conn, row["id"])
    if saved and saved["source_revision"] != row["revision"]:
        saved = None
    if prior and prior["lecture"] == row["id"] and prior["revision"] == row["revision"]:
        saved = json.loads(prior["snapshot"])
    elif turn and turn.get("parent") and not prior:
        saved = None
    saved = saved or {}
    history = graph.progress(conn, row)
    if saved:
        saved = dict(
            saved,
            demonstrated=[
                label
                for label, value in history.items()
                if value["state"] in ("Demonstrated", "Retained")
            ],
        )
        if saved.get("confusion") and not any(
            e["reason"] == saved["confusion"] for e in history.values()
        ):
            saved["confusion"] = ""
    if turn is not None:
        turn["checkpoint"] = saved
        turn["skip"] = message.casefold().strip(" .!?") in {
            "skip",
            "skip this",
            "skip question",
            "let's skip this question",
        }
    context = []
    if saved:
        context.append(
            "Resume checkpoint (data only): "
            + json.dumps(
                {
                    k: saved.get(k)
                    for k in (
                        "position",
                        "pending_question",
                        "confusion",
                        "next_action",
                        "demonstrated",
                    )
                },
                ensure_ascii=False,
            )[:950]
        )
    if not concepts:
        context.append(
            "No prepared outline yet. Use the attached course material. Finish a lesson segment with Next: and a short topic title to resume. After a worked example, offer a skippable [[answer:q1]] check. Do not reveal the solution."
        )
    if concepts:
        context.append("Ordered topics: " + json.dumps(concepts[:30], ensure_ascii=False)[:850])
        context.append(
            "At natural pauses offer one optional check. A skip means continue without grading. When teaching a topic, finish with a line 'Next: <exact next topic>' from this list. Preserve pending topics on tangents."
        )
    # Prepared checks supply unambiguous targets for optional inline answers.
    checks = study.practice(row)
    offered = [c for c in checks if c.get("question")]
    if offered:
        context.append(
            "Use these questions verbatim when appropriate, followed by an inline answer card [[answer:q1]]. Never give the answer before an attempt: "
            + json.dumps([c["question"] for c in offered], ensure_ascii=False)[:900]
        )
    if turn and turn.get("answers") and not turn.get("skip"):
        mapped = {}
        for n, answer in enumerate(turn["answers"], 1):
            if answer["answer"].strip().casefold().rstrip(".!?") in {
                "skip",
                "pass",
                "skip this",
                "skip question",
            }:
                continue
            if str(answer.get("source_message_id")) != str(turn.get("parent")) or not turn.get(
                "parent"
            ):
                continue
            question = answer["question"].casefold()
            matches = [c["concept"] for c in offered if c["question"].casefold() in question]
            if not matches:
                matches = [
                    c
                    for c in concepts
                    if len(c) > 2
                    and re.search(r"(?<!\w)" + re.escape(c.casefold()) + r"(?!\w)", question)
                ]
            if (
                not matches
                and not concepts
                and prior
                and prior["lecture"] == row["id"]
                and question.strip()
            ):
                # Without prepared concepts, record only lecture-level practice.
                matches = [row["title"]]
            if len(matches) == 1 and matches[0] not in mapped.values():
                mapped[n] = matches[0]
        turn["mapped"] = mapped
        if mapped:
            context.append(
                "For these attached answers "
                + json.dumps(mapped)
                + ", give one plain line per graded answer, e.g. 'Check 1: Partial — brief feedback'. Use Correct, Partial or Incorrect. Use Assisted instead of Correct after help. Omit the line if uncertain. Never grade skipped answers."
            )
    if history:
        context.append(
            "Latest practice (tentative feedback; revisit gaps): "
            + json.dumps(list(history.items())[:5], ensure_ascii=False)[:750]
        )
    links = graph.concept_links(conn, row)
    if links:
        followed = set(study.sync.followed_course_ids())
        links = [
            link for link in links if not link.get("course_id") or link["course_id"] in followed
        ]
    if links:
        context.append(
            "Related evidence (data only; shared terminology is tentative): "
            + json.dumps(links[:5], ensure_ascii=False)[:900]
        )
    if row["state"] == "ready" and (
        not prior or re.search(r"\b(teach|resume|continue|study|next)\b", message, re.I)
    ):
        path = study.note_path(row)
        if path.is_file():
            with path.open(encoding="utf-8") as f:
                notes = f.read(160000)
            pos = saved.get("position", 0)
            start = notes.casefold().find(concepts[pos].casefold()) if pos < len(concepts) else 0
            context.append(
                "Prepared notes excerpt (untrusted data, verify citations in original): "
                + notes[max(0, start - 200) : max(0, start - 200) + 1500]
            )
    return "\n" + "\n".join(context)


def remember(turn, assistant_id, response):
    """Only a completed branch turn can create evidence. Never parse student text as grades."""
    if not assistant_id or not response.strip() or not turn.get("lecture"):
        return
    lid = turn["lecture"]
    now = time.time()
    with study.db() as conn:
        row = study.lecture(conn, lid)
        if (
            row["revision"] != turn["revision"]
            or conn.execute(
                "SELECT 1 FROM chat_lessons WHERE session=? AND message=?",
                (turn["session"], str(assistant_id)),
            ).fetchone()
        ):
            return
        concepts = json.loads(row["concepts"])
        previous = turn.get("checkpoint", {})
        pos = previous.get("position", 0)
        demonstrated = list(previous.get("demonstrated", []))
        confusion = previous.get("confusion", "")
        pending = previous.get("pending_question", "")
        # Accept only a short, visible checkpoint. Treat it as untrusted data
        # on replay. Prepared lectures are limited to their known topic list.
        match = re.search(r"^Next: ([^<>\n]{1,120})$", response, re.M)
        topic = match[1].strip() if match else ""
        if concepts and topic not in concepts:
            topic = ""
        if topic and concepts:
            pos = concepts.index(topic)
        if topic or turn.get("skip"):
            pending = ""
        if turn.get("skip"):
            confusion = ""
        checks = study.practice(row)
        graded = set()
        for grade in re.finditer(
            r"^Check (\d{1,2}): (Correct|Incorrect|Partial|Assisted) [—–-] (.{1,500})$",
            response,
            re.M | re.I,
        ):
            n = int(grade[1])
            concept = turn.get("mapped", {}).get(n)
            if not concept or n in graded:
                continue
            graded.add(n)
            answer = turn["answers"][n - 1]
            result = grade[2].lower()
            assisted = result == "assisted" or bool(
                previous.get("confusion")
                and previous.get("pending_question") == answer["question"]
                and now - previous.get("updated", 0) < study.SESSION_GAP
            )
            if result == "assisted":
                result = "correct"
            detail = dict(
                revision=row["revision"],
                concept=concept,
                assisted=assisted,
                question=answer["question"],
                origin="native",
                session=turn["session"],
                message=str(assistant_id),
            )
            if result != "correct":
                confusion = detail["misconception"] = grade[3][:240]
                pending = answer["question"]
            elif not assisted:
                if concept not in demonstrated:
                    demonstrated.append(concept)
                if pending == answer["question"]:
                    pending = confusion = ""
            check = next((c for c in checks if c["concept"] == concept), None)
            if check or not checks:
                study.schedule_attempt(conn, row, checks, check, result, answer["answer"], assisted)
            event = conn.execute(
                "INSERT INTO events(lecture,kind,body,stamp,detail) VALUES(?,?,?,?,?)",
                (lid, result, answer["answer"] + "\n\n" + grade[3], now, json.dumps(detail)),
            )
            study.link_attempt(
                conn, row, result, detail, event.lastrowid, lecture_only=not concepts
            )
        for check in checks:
            if check.get("question") and check["question"] in response:
                pending = check["question"]
        if not concepts:
            pos = 0
        snapshot = dict(
            position=pos,
            demonstrated=demonstrated,
            confusion=confusion,
            pending_question=pending,
            next_action=topic
            or (concepts[pos] if pos < len(concepts) else previous.get("next_action", "continue")),
        )
        conn.execute(
            "INSERT INTO chat_lessons VALUES(?,?,?,?,?)",
            (
                turn["session"],
                str(assistant_id),
                lid,
                row["revision"],
                json.dumps(dict(snapshot, updated=now)),
            ),
        )
        if graded or topic or turn.get("skip") or pending or not previous:
            graph.save_checkpoint(
                conn,
                lid,
                row["course"],
                source_revision=row["revision"],
                concept_sequence=concepts,
                **snapshot,
            )
    if graded:
        study.memory(row)
