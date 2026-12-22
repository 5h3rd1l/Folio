import sqlite3

import pytest

from deeptutor.services.classroom.graph import (
    checkpoint,
    edge,
    install,
    node,
    rebuild_from_lectures,
    save_checkpoint,
    sync_lecture_concepts,
    sync_lecture_relationships,
    traverse,
)


def test_graph_is_idempotent_and_rejects_prerequisite_cycles():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    node(conn, "a", "concept", "A")
    node(conn, "b", "concept", "B")
    edge(conn, "a", "b", "REQUIRES", evidence=[("lecture", "lec-1", "slide 2")])
    edge(conn, "a", "b", "REQUIRES")
    assert conn.execute("select count(*) from graph_edges").fetchone()[0] == 1
    with pytest.raises(ValueError, match="cycle"):
        edge(conn, "b", "a", "REQUIRES")
    assert traverse(conn, "a", max_hops=1)[0]["id"] == "b"


def test_checkpoint_round_trips_and_replaces_by_lecture():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    save_checkpoint(
        conn,
        "lecture:1",
        "course:1",
        concept_sequence=("a", "b"),
        position=1,
        introduced=("a",),
        pending_question="What next?",
    )
    save_checkpoint(
        conn, "lecture:1", "course:1", position=2, demonstrated=("a",), next_action="continue"
    )
    saved = checkpoint(conn, "lecture:1")
    assert saved["position"] == 2
    assert saved["demonstrated"] == ["a"]
    assert saved["concept_sequence"] == []


def test_lecture_concepts_are_revision_scoped_and_replaced():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    node(conn, "lecture:l", "lecture", "Lecture")
    node(conn, "course:c", "course", "Course")
    sync_lecture_concepts(conn, "l", "c", "r1", ["MPI", "Ranks"])
    sync_lecture_concepts(conn, "l", "c", "r2", ["MPI"])
    rows = traverse(conn, "lecture:l", max_hops=1, edge_types={"TEACHES"})
    assert [row["label"] for row in rows] == ["MPI"]


def test_attempt_relationships_can_remain_tentative():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    node(conn, "attempt:1", "attempt", "incorrect attempt")
    node(conn, "concept:1", "concept", "Reduce")
    edge(conn, "attempt:1", "concept:1", "STRUGGLED_WITH", tentative=True, confidence=0.0)
    row = conn.execute("select tentative, confidence from graph_edges").fetchone()
    assert (row[0], row[1]) == (1, 0.0)


def test_rebuild_preserves_attempts_and_recreates_source_edges():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    conn.execute(
        "CREATE TABLE lectures(id TEXT, course TEXT, title TEXT, revision TEXT, concepts TEXT, active INTEGER)"
    )
    conn.execute("INSERT INTO lectures VALUES('l','c','Lecture 1','r','[\"MPI\"]',1)")
    node(conn, "attempt:1", "attempt", "attempt")
    node(conn, "concept:old", "concept", "old")
    edge(conn, "attempt:1", "concept:old", "STRUGGLED_WITH")
    assert rebuild_from_lectures(conn) == 1
    assert conn.execute("select valid from graph_edges where source='attempt:1'").fetchone()[0] == 1
    assert traverse(conn, "lecture:l", max_hops=1, edge_types={"TEACHES"})[0]["label"] == "MPI"


def test_relationship_extraction_only_links_known_concepts():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    node(conn, "concept:l:a", "concept", "A")
    node(conn, "concept:l:b", "concept", "B")
    sync_lecture_relationships(
        conn,
        "l",
        "r",
        [
            {"source": "A", "target": "B", "type": "REQUIRES", "evidence": "slide 2"},
            {"source": "A", "target": "Missing", "type": "REQUIRES", "evidence": "x"},
        ],
    )
    assert conn.execute("select count(*) from graph_edges where type='REQUIRES'").fetchone()[0] == 1


def test_traversal_is_bounded_across_relationship_neighborhood():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    for name in "abc":
        node(conn, name, "concept", name.upper())
    edge(conn, "a", "b", "RELATED_TO")
    edge(conn, "b", "c", "REQUIRES")
    assert [row["id"] for row in traverse(conn, "a", max_hops=1)] == ["b"]
    assert {row["id"] for row in traverse(conn, "a", max_hops=2)} == {"b", "c"}


def test_reindex_deduplicates_evidence_respects_corrections_and_retires_stale_links():
    from deeptutor.services.classroom.graph import correct

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    install(conn)
    node(conn, "lecture:l", "lecture", "Intro")
    node(conn, "lecture:other", "lecture", "Intro")
    for _ in range(2):
        sync_lecture_concepts(conn, "l", "c", "v1", ["X", "Y"])
        sync_lecture_relationships(
            conn, "l", "v1", [dict(source="X", target="Y", type="REQUIRES", evidence="X uses Y")]
        )
    assert conn.execute("select count(*) from graph_evidence").fetchone()[0] == 3
    link = traverse(conn, "lecture:l")[0]
    assert link["type"] == "concept" and link["relation"] == "TEACHES"
    correct(conn, link["edge_id"])
    sync_lecture_concepts(conn, "l", "c", "v1", ["X", "Y"])
    assert len(traverse(conn, "lecture:l")) == 1
    sync_lecture_concepts(conn, "l", "c", "v2", ["X"])
    assert not conn.execute("select 1 from graph_edges where type='REQUIRES' and valid").fetchone()
