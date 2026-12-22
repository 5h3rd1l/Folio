"""Small, provenance-aware knowledge graph stored in the personal study DB."""

from __future__ import annotations

from collections import deque
import json
import sqlite3
import time

NODE_TYPES = {
    "course",
    "lecture",
    "concept",
    "algorithm",
    "definition",
    "implementation",
    "assessment",
    "session",
    "attempt",
}
EDGE_TYPES = {
    "PART_OF",
    "TEACHES",
    "REQUIRES",
    "RELATED_TO",
    "CONTRASTS_WITH",
    "APPLIES_TO",
    "EXPLAINS",
    "ATTEMPTED",
    "STRUGGLED_WITH",
    "DEMONSTRATED",
    "ASSESSES",
    "SUPPORTED_BY",
    "SUPERSEDES",
}


def install(conn: sqlite3.Connection) -> None:
    """Install graph storage; safe to call from every study DB migration."""
    schema = """
    CREATE TABLE IF NOT EXISTS graph_nodes(
      id TEXT PRIMARY KEY, type TEXT NOT NULL, label TEXT NOT NULL,
      owner TEXT NOT NULL DEFAULT 'personal', source_revision TEXT NOT NULL DEFAULT '',
      created REAL NOT NULL, updated REAL NOT NULL,
      CHECK(type IN ('course','lecture','concept','algorithm','definition','implementation','assessment','session','attempt'))
    );
    DROP INDEX IF EXISTS graph_node_labels;
    CREATE INDEX IF NOT EXISTS graph_labels
      ON graph_nodes(owner, type, label, source_revision);
    CREATE TABLE IF NOT EXISTS graph_edges(
      id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, target TEXT NOT NULL,
      type TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 1,
      tentative INTEGER NOT NULL DEFAULT 0, valid INTEGER NOT NULL DEFAULT 1,
      owner TEXT NOT NULL DEFAULT 'personal', source_revision TEXT NOT NULL DEFAULT '',
      created REAL NOT NULL, updated REAL NOT NULL,
      FOREIGN KEY(source) REFERENCES graph_nodes(id), FOREIGN KEY(target) REFERENCES graph_nodes(id),
      UNIQUE(source, target, type, owner, source_revision)
    );
    CREATE INDEX IF NOT EXISTS graph_edges_source ON graph_edges(owner, source, valid, type);
    CREATE INDEX IF NOT EXISTS graph_edges_target ON graph_edges(owner, target, valid, type);
    CREATE TABLE IF NOT EXISTS graph_evidence(
      id INTEGER PRIMARY KEY AUTOINCREMENT, edge_id INTEGER NOT NULL, kind TEXT NOT NULL,
      reference TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
      FOREIGN KEY(edge_id) REFERENCES graph_edges(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS graph_evidence_edge ON graph_evidence(edge_id);
    CREATE TABLE IF NOT EXISTS graph_dismissed(edge_id INTEGER PRIMARY KEY REFERENCES graph_edges(id));
    CREATE TABLE IF NOT EXISTS chat_lessons(
      session TEXT, message TEXT, lecture TEXT, revision TEXT, snapshot TEXT,
      PRIMARY KEY(session,message)
    );
    CREATE TABLE IF NOT EXISTS lesson_checkpoints(
      lecture TEXT PRIMARY KEY, course TEXT NOT NULL, source_revision TEXT NOT NULL DEFAULT '',
      concept_sequence TEXT NOT NULL DEFAULT '[]', position INTEGER NOT NULL DEFAULT 0,
      introduced TEXT NOT NULL DEFAULT '[]', demonstrated TEXT NOT NULL DEFAULT '[]',
      pending_question TEXT NOT NULL DEFAULT '', confusion TEXT NOT NULL DEFAULT '',
      next_action TEXT NOT NULL DEFAULT '', updated REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS lesson_checkpoints_course ON lesson_checkpoints(course);
    """
    for statement in schema.split(";"):
        if statement.strip():
            conn.execute(statement)
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='graph_unique_evidence'"
    ).fetchone():
        conn.execute("""DELETE FROM graph_evidence WHERE id NOT IN
            (SELECT min(id) FROM graph_evidence GROUP BY edge_id,kind,reference,detail)""")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS graph_unique_evidence ON graph_evidence(edge_id,kind,reference,detail)"
        )


def node(
    conn, node_id: str, node_type: str, label: str, *, owner="personal", source_revision=""
) -> str:
    if node_type not in NODE_TYPES or not node_id or not label:
        raise ValueError("invalid graph node")
    now = time.time()
    conn.execute(
        """INSERT INTO graph_nodes(id,type,label,owner,source_revision,created,updated)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label,source_revision=excluded.source_revision,updated=excluded.updated WHERE label!=excluded.label OR source_revision!=excluded.source_revision""",
        (node_id, node_type, label, owner, source_revision, now, now),
    )
    return node_id


def edge(
    conn,
    source: str,
    target: str,
    edge_type: str,
    *,
    owner="personal",
    source_revision="",
    confidence=1.0,
    tentative=False,
    evidence=None,
) -> int:
    if edge_type not in EDGE_TYPES or source == target and edge_type == "REQUIRES":
        raise ValueError("invalid graph relationship")
    if (
        not conn.execute(
            "select 1 from graph_nodes where id=? and owner=?", (source, owner)
        ).fetchone()
        or not conn.execute(
            "select 1 from graph_nodes where id=? and owner=?", (target, owner)
        ).fetchone()
    ):
        raise ValueError("graph relationship references an unknown node")
    if edge_type == "REQUIRES":
        found = conn.execute(
            """WITH RECURSIVE reach(id) AS (
            SELECT target FROM graph_edges WHERE source=? AND type='REQUIRES' AND valid=1 AND owner=?
            UNION SELECT e.target FROM graph_edges e JOIN reach r ON e.source=r.id
            WHERE e.type='REQUIRES' AND e.valid=1 AND e.owner=?
        ) SELECT 1 FROM reach WHERE id=? LIMIT 1""",
            (target, owner, owner, source),
        ).fetchone()
        if found:
            raise ValueError("prerequisite cycle")
    now = time.time()
    row = conn.execute(
        """INSERT INTO graph_edges(source,target,type,confidence,tentative,owner,source_revision,created,updated)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(source,target,type,owner,source_revision) DO UPDATE SET
        confidence=excluded.confidence,tentative=excluded.tentative,valid=NOT EXISTS(SELECT 1 FROM graph_dismissed WHERE edge_id=graph_edges.id),updated=excluded.updated RETURNING id""",
        (
            source,
            target,
            edge_type,
            max(0.0, min(1.0, confidence)),
            int(tentative),
            owner,
            source_revision,
            now,
            now,
        ),
    ).fetchone()
    edge_id = row[0]
    for kind, reference, detail in evidence or ():
        conn.execute(
            "INSERT OR IGNORE INTO graph_evidence(edge_id,kind,reference,detail,created) VALUES(?,?,?,?,?)",
            (edge_id, kind, reference, detail, now),
        )
    return edge_id


def correct(conn, edge_id: int, *, replacement: tuple[str, str, str] | None = None) -> None:
    conn.execute("INSERT OR IGNORE INTO graph_dismissed VALUES(?)", (edge_id,))
    conn.execute("UPDATE graph_edges SET valid=0,updated=? WHERE id=?", (time.time(), edge_id))
    if replacement:
        edge(conn, *replacement)


def undo_correction(conn, edge_id):
    item = conn.execute(
        """SELECT e.* FROM graph_edges e JOIN graph_dismissed d ON d.edge_id=e.id
        WHERE e.id=? AND e.owner='personal'""",
        (edge_id,),
    ).fetchone()
    if not item:
        raise ValueError("Correction already undone or unavailable.")
    if item["source_revision"]:
        parts = item["source"].split(":", 2)
        if (
            len(parts) < 2
            or not conn.execute(
                "SELECT 1 FROM lectures WHERE active AND id=? AND revision=?",
                (parts[1], item["source_revision"]),
            ).fetchone()
        ):
            raise ValueError("Lecture changed. Reload before editing memory.")
    conn.execute("DELETE FROM graph_dismissed WHERE edge_id=?", (edge_id,))
    edge(
        conn,
        item["source"],
        item["target"],
        item["type"],
        source_revision=item["source_revision"],
        confidence=item["confidence"],
        tentative=bool(item["tentative"]),
    )


def traverse(
    conn, start: str, *, owner="personal", max_hops=1, edge_types=None, limit=12
) -> list[dict]:
    if max_hops < 0 or limit < 1:
        raise ValueError("invalid traversal bounds")
    allowed = set(edge_types or EDGE_TYPES)
    if not allowed <= EDGE_TYPES:
        raise ValueError("invalid relationship type")
    seen, queue, result = {start}, deque([(start, 0)]), []
    while queue and len(result) < limit:
        current, depth = queue.popleft()
        if depth == max_hops:
            continue
        marks = ",".join("?" for _ in allowed)
        rows = conn.execute(
            f"""SELECT n.*, e.id AS edge_id, e.source, e.target, e.type AS relation, e.confidence, e.tentative, e.source_revision AS edge_revision
            FROM graph_edges e JOIN graph_nodes n ON n.id=CASE WHEN e.source=? THEN e.target ELSE e.source END
            WHERE e.owner=? AND e.valid=1 AND (e.source=? OR e.target=?) AND e.type IN ({marks}) ORDER BY e.tentative, e.confidence DESC, e.id""",
            (current, owner, current, current, *allowed),
        ).fetchall()
        for row in rows:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            result.append(dict(row))
            queue.append((row["id"], depth + 1))
            if len(result) >= limit:
                break
    return result


def save_checkpoint(
    conn,
    lecture: str,
    course: str,
    *,
    source_revision="",
    concept_sequence=(),
    position=0,
    introduced=(),
    demonstrated=(),
    pending_question="",
    confusion="",
    next_action="",
) -> None:
    """Persist only lesson state; reading position and practice evidence stay separate."""
    if not lecture or not course or position < 0:
        raise ValueError("invalid lesson checkpoint")
    now = time.time()
    conn.execute(
        """INSERT INTO lesson_checkpoints
        (lecture,course,source_revision,concept_sequence,position,introduced,demonstrated,
         pending_question,confusion,next_action,updated)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(lecture) DO UPDATE SET course=excluded.course,source_revision=excluded.source_revision,
        concept_sequence=excluded.concept_sequence,position=excluded.position,introduced=excluded.introduced,
        demonstrated=excluded.demonstrated,pending_question=excluded.pending_question,
        confusion=excluded.confusion,next_action=excluded.next_action,updated=excluded.updated""",
        (
            lecture,
            course,
            source_revision,
            json.dumps(list(concept_sequence)),
            position,
            json.dumps(list(introduced)),
            json.dumps(list(demonstrated)),
            pending_question,
            confusion,
            next_action,
            now,
        ),
    )


def checkpoint(conn, lecture: str) -> dict | None:
    row = conn.execute("SELECT * FROM lesson_checkpoints WHERE lecture=?", (lecture,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    for key in ("concept_sequence", "introduced", "demonstrated"):
        result[key] = json.loads(result[key])
    return result


def sync_lecture_concepts(
    conn, lecture: str, course: str, revision: str, concepts: list[str]
) -> None:
    """Replace only this lecture revision's generated concept relationships."""
    lecture_id = f"lecture:{lecture}"
    course_id = f"course:{course}"
    conn.execute(
        "UPDATE graph_edges SET valid=0,updated=? WHERE source=? AND type='TEACHES' AND valid=1",
        (time.time(), lecture_id),
    )
    conn.execute(
        """UPDATE graph_edges SET valid=0 WHERE
        (source=? AND type='PART_OF' AND source_revision<>?) OR
        (instr(source,?)=1 AND source_revision<>'' AND source_revision<>?)""",
        (lecture_id, revision, f"concept:{lecture}:", revision),
    )
    conn.execute(
        "DELETE FROM lesson_checkpoints WHERE lecture=? AND source_revision<>?", (lecture, revision)
    )
    for label in dict.fromkeys(c.strip() for c in concepts if c and c.strip()):
        concept_id = f"concept:{lecture}:{label.casefold()}"
        node(conn, concept_id, "concept", label, source_revision=revision)
        edge(
            conn,
            lecture_id,
            concept_id,
            "TEACHES",
            source_revision=revision,
            evidence=[("lecture", lecture, revision)],
        )
    # Keep the course relationship available even when a lecture has no concepts.
    if conn.execute("select 1 from graph_nodes where id=?", (course_id,)).fetchone():
        edge(conn, lecture_id, course_id, "PART_OF", source_revision=revision)


def sync_lecture_relationships(
    conn, lecture: str, revision: str, relationships: list[dict]
) -> None:
    conn.execute(
        """UPDATE graph_edges SET valid=0 WHERE instr(source,?)=1
        AND source_revision=? AND type IN ('REQUIRES','RELATED_TO','CONTRASTS_WITH','APPLIES_TO','EXPLAINS')""",
        (f"concept:{lecture}:", revision),
    )
    concepts = {
        row["label"].casefold(): row["id"]
        for row in conn.execute(
            "SELECT id,label FROM graph_nodes WHERE instr(id,?)=1 AND source_revision IN (?,'')",
            (f"concept:{lecture}:", revision),
        )
    }
    allowed = {"REQUIRES", "RELATED_TO", "CONTRASTS_WITH", "APPLIES_TO", "EXPLAINS"}
    for relation in relationships:
        source = concepts.get(relation.get("source", "").casefold())
        target = concepts.get(relation.get("target", "").casefold())
        if not source or not target or relation.get("type") not in allowed:
            continue
        try:
            edge(
                conn,
                source,
                target,
                relation["type"],
                source_revision=revision,
                tentative=relation["type"] != "REQUIRES",
                evidence=[("lecture", lecture, relation.get("evidence", ""))],
            )
        except ValueError as exc:
            # Reject a cyclic generated prerequisite without losing a reviewed lesson.
            if str(exc) != "prerequisite cycle":
                raise


def rebuild_from_lectures(conn: sqlite3.Connection) -> int:
    """Rebuild source-derived graph state from the authoritative lecture table."""
    rows = conn.execute(
        "SELECT id,course,title,revision,concepts FROM lectures WHERE active=1"
    ).fetchall()
    conn.execute(
        "UPDATE graph_edges SET valid=0,updated=? WHERE type IN ('PART_OF','TEACHES')",
        (time.time(),),
    )
    rebuilt = 0
    for row in rows:
        course_id = f"course:{row['course']}"
        lecture_id = f"lecture:{row['id']}"
        if not conn.execute("SELECT 1 FROM graph_nodes WHERE id=?", (course_id,)).fetchone():
            node(conn, course_id, "course", row["course"])
        node(conn, lecture_id, "lecture", row["title"], source_revision=row["revision"] or "")
        concepts = json.loads(row["concepts"] or "[]")
        sync_lecture_concepts(conn, row["id"], row["course"], row["revision"] or "", concepts)
        rebuilt += 1
    return rebuilt


def concept_links(conn, row):
    """Resolve edges for the current revision, plus tentative exact-name bridges."""
    base = "lecture:" + row["id"]
    links = [
        dict(r)
        for r in conn.execute(
            """
        SELECT a.label AS topic,b.label AS other,e.type AS relation,e.tentative,e.id AS edge_id
        FROM graph_edges t JOIN graph_nodes a ON a.id=t.target
        JOIN graph_edges e ON e.source=a.id AND e.valid=1
        JOIN graph_nodes b ON b.id=e.target
        WHERE t.source=? AND t.valid=1 AND t.type='TEACHES'
        AND t.source_revision=? AND e.type IN ('REQUIRES','RELATED_TO','CONTRASTS_WITH','APPLIES_TO','EXPLAINS')
        ORDER BY e.tentative,e.id LIMIT 30""",
            (base, row["revision"]),
        )
    ]
    bridges = conn.execute(
        """
        SELECT a.label AS topic,l.title AS other,l.id AS lecture,course.label AS course,l.course AS course_id,
        'SHARED_TERM' AS relation,1 AS tentative,
        (SELECT CASE WHEN attempt.type='DEMONSTRATED' AND attempt.tentative=0
            THEN 'independent success' ELSE 'needs checking' END
         FROM graph_edges attempt WHERE attempt.valid AND attempt.target=b.id
         AND attempt.source_revision=l.revision AND attempt.type IN ('DEMONSTRATED','STRUGGLED_WITH')
         ORDER BY attempt.id DESC LIMIT 1) AS practice
        FROM graph_edges t JOIN graph_nodes a ON a.id=t.target
        JOIN graph_nodes b ON b.label=a.label COLLATE NOCASE AND b.type='concept'
        JOIN graph_edges u ON u.target=b.id AND u.type='TEACHES' AND u.valid
        JOIN lectures l ON u.source='lecture:'||l.id AND l.revision=u.source_revision
        JOIN graph_nodes course ON course.id='course:'||l.course
        WHERE t.source=? AND t.valid AND t.type='TEACHES' AND l.active AND l.course<>?
        AND length(a.label)>=3 ORDER BY practice DESC,l.id LIMIT 3""",
        (base, row["course"]),
    )
    return links + [dict(r) for r in bridges]


def progress(conn, row):
    """Most recent practice per concept, excluding dismissed or stale observations."""
    latest = {}
    for item in conn.execute(
        """
      SELECT c.label,e.type,e.tentative,e.id,e.created,ev.detail FROM graph_edges e
      JOIN graph_nodes c ON c.id=e.target LEFT JOIN graph_evidence ev ON ev.edge_id=e.id AND ev.kind='attempt'
      WHERE e.valid AND e.source_revision=? AND (instr(e.target,?)=1 OR e.target=?)
        AND e.type IN ('DEMONSTRATED','STRUGGLED_WITH') ORDER BY e.id DESC""",
        (row["revision"], f"concept:{row['id']}:", f"lecture:{row['id']}"),
    ):
        state = latest.get(item["label"])
        success = item["type"] == "DEMONSTRATED" and not item["tentative"]
        if state is None:
            latest[item["label"]] = dict(
                state="Demonstrated" if success else "Developing",
                edge_id=item["id"],
                reason=item["detail"] or "",
                stamp=item["created"],
                attempts=1,
            )
        else:
            state["attempts"] += 1
            if (
                success
                and state["state"] == "Demonstrated"
                and state["stamp"] - item["created"] >= 86400
            ):
                state["state"] = "Retained"
    return latest
