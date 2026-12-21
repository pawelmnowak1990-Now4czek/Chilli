"""Topic notes (stage 7c): reading them, one topic per save, the topic in search results and the export."""

import io
import json
import zipfile
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest

from app import curator, export, search, topics


def insert_save(conn: psycopg.Connection, title: str) -> UUID:
    save_id = uuid4()
    conn.execute(
        "INSERT INTO saves (id, source_type, title, summary, content_text, processed_at)"
        " VALUES (%s, 'link', %s, '', '', now())",
        (save_id, title),
    )
    return save_id


def test_topic_name_is_unique_regardless_of_case(db_conn: psycopg.Connection) -> None:
    topics.create_topic(db_conn, "Balcony  garden")
    assert topics.find_by_name(db_conn, "balcony garden") is not None
    with pytest.raises(psycopg.errors.UniqueViolation):
        topics.create_topic(db_conn, "BALCONY GARDEN")


def test_empty_topic_name_is_refused(db_conn: psycopg.Connection) -> None:
    with pytest.raises(ValueError):
        topics.create_topic(db_conn, "   ")


def test_a_save_belongs_to_one_topic_only(db_conn: psycopg.Connection) -> None:
    save = insert_save(db_conn, "Tomatoes")
    garden = topics.create_topic(db_conn, "Garden")
    cooking = topics.create_topic(db_conn, "Cooking")
    assert topics.add_saves(db_conn, garden, [save]) == 1
    assert topics.add_saves(db_conn, cooking, [save]) == 0
    assert topics.get_topic(db_conn, "cooking")["saves"] == []
    assert [s["title"] for s in topics.get_topic(db_conn, "garden")["saves"]] == ["Tomatoes"]


def test_list_and_get_topic(db_conn: psycopg.Connection) -> None:
    garden = topics.create_topic(db_conn, "Garden")
    topics.add_saves(db_conn, garden, [insert_save(db_conn, "Tomatoes"), insert_save(db_conn, "Basil")])
    db_conn.execute("UPDATE topics SET note = 'Water daily.', open_questions = '{\"When to sow?\"}', curated_at = now()")
    topics.create_topic(db_conn, "Waiting")

    listed = topics.list_topics(db_conn)
    assert [(t["name"], t["saves"], t["open_questions"]) for t in listed] == [("Garden", 2, 1), ("Waiting", 0, 0)]
    topic = topics.get_topic(db_conn, "GARDEN")
    assert topic["note"] == "Water daily." and topic["open_questions"] == ["When to sow?"]
    assert "id" not in topic
    assert topics.get_topic(db_conn, "nope") is None


def test_search_results_and_get_save_name_the_topic(db_conn: psycopg.Connection) -> None:
    save = insert_save(db_conn, "Tomatoes in pots")
    insert_save(db_conn, "Tomatoes without a topic")
    topics.add_saves(db_conn, topics.create_topic(db_conn, "Garden"), [save])
    results = search.search_saves(db_conn, "tomatoes", [0.1] * 384)
    by_title = {r["title"]: r["topic"] for r in results}
    assert by_title == {"Tomatoes in pots": "Garden", "Tomatoes without a topic": None}
    assert search.get_save(db_conn, save)["topic"] == "Garden"


def test_export_contains_topic_notes_linked_to_save_notes(db_conn: psycopg.Connection, images_dir: Path) -> None:
    save = insert_save(db_conn, "Tomatoes in pots")
    garden = topics.create_topic(db_conn, "Balcony garden")
    topics.add_saves(db_conn, garden, [save])
    db_conn.execute("UPDATE topics SET note = 'Water daily.', open_questions = '{\"When to sow?\"}'")

    buffer = io.BytesIO()
    export.write_export(db_conn, buffer)
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        names = archive.namelist()
        note = archive.read("topics/balcony-garden.md").decode()
        listed = json.loads(archive.read("topics.json"))
    save_note = next(n for n in names if n.startswith("markdown/"))
    assert "Water daily." in note and "- When to sow?" in note
    assert f"(../{save_note})" in note
    assert listed[0]["name"] == "Balcony garden" and listed[0]["saves"] == [str(save)]


def test_a_long_name_finds_the_topic_it_created(db_conn: psycopg.Connection) -> None:
    long_name = "Very long topic name " * 10
    topic_id = topics.create_topic(db_conn, long_name)
    assert topics.find_by_name(db_conn, long_name) == topic_id
    assert topics.get_topic(db_conn, long_name) is not None


def test_topics_with_the_same_file_name_are_all_in_the_export(db_conn: psycopg.Connection, images_dir: Path) -> None:
    """Names in a non-Latin script all give the same slug; each note still needs its own file."""
    for name in ("Поиск", "Базы данных"):
        topics.create_topic(db_conn, name)
    buffer = io.BytesIO()
    export.write_export(db_conn, buffer)
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        files = [n for n in archive.namelist() if n.startswith("topics/")]
        assert len(files) == len(set(files)) == 2
        assert {archive.read(n).decode().splitlines()[0] for n in files} == {"# Поиск", "# Базы данных"}


def test_hidden_duplicates_do_not_show_in_a_topic(db_conn: psycopg.Connection) -> None:
    """A screenshot hidden under its link after it got a topic is no longer a save of its own."""
    shown, hidden = insert_save(db_conn, "link"), insert_save(db_conn, "zrzut")
    topic_id = topics.create_topic(db_conn, "T")
    topics.add_saves(db_conn, topic_id, [shown, hidden])
    db_conn.execute("UPDATE saves SET duplicate_of = %s WHERE id = %s", (shown, hidden))

    assert [s["title"] for s in topics.get_topic(db_conn, "T")["saves"]] == ["link"]
    assert topics.list_topics(db_conn)[0]["saves"] == 1
    assert [item.title for item in curator.topic_items(db_conn, topic_id)] == ["link"]
