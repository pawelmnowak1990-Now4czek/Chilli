"""The curator (stage 7c) with a fake model: grouping, notes, the call limit, failures, gaps and misses."""

import re
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest

from app import curator, curator_llm, topics
from app.curator_llm import Grouping, OutdatedItem, SaveItem, TopicGroup, TopicNote

TABLES = ("topics", "topic_saves", "curator_runs", "curator_offers", "knowledge_gaps", "search_misses")


def unit(index: int) -> list[float]:
    vector = [0.0] * 384
    vector[index] = 1.0
    return vector


def vector_text(vector: list[float]) -> str:
    return "[" + ",".join(str(x) for x in vector) + "]"


def insert_save(conn: psycopg.Connection, title: str, vector: list[float] | None = None, days_ago: int = 0) -> UUID:
    save_id = uuid4()
    conn.execute(
        """INSERT INTO saves (id, source_type, title, summary, content_text, processed_at, embedding, created_at)
           VALUES (%s, 'link', %s, %s, '', now(), %s::vector, now() - make_interval(days => %s))""",
        (save_id, title, f"About {title}", vector_text(vector) if vector else None, days_ago),
    )
    return save_id


def numbers_by_title(prompt: str) -> dict[str, int]:
    """'3. Tomatoes [tags]' lines of the grouping prompt -> {'Tomatoes': 3}."""
    return {m.group(2): int(m.group(1)) for m in re.finditer(r"^(\d+)\. (.+?)(?: \[.*\])?$", prompt, re.M)}


class FakeModel:
    """Answers grouping with `group(prompt)` and notes with `note(prompt)`; records every call."""

    def __init__(
        self,
        group: Callable[[str], list[TopicGroup]] = lambda prompt: [],
        note: Callable[[str], TopicNote] = lambda prompt: TopicNote(note="A note [1].", open_questions=["Why?"], outdated=[]),
    ) -> None:
        self.group, self.note = group, note
        self.calls: list[str] = []

    def parse(self, *, system: str, content: list[Any], schema: type, max_tokens: int, model: str) -> Any:
        prompt = content[0].text
        self.calls.append(schema.__name__)
        if schema is Grouping:
            return Grouping(groups=self.group(prompt))
        return self.note(prompt)


def by_prefix(**topics_by_prefix: str) -> Callable[[str], list[TopicGroup]]:
    """A grouping answer: every save whose title starts with a prefix goes to that prefix's topic."""

    def group(prompt: str) -> list[TopicGroup]:
        numbers = numbers_by_title(prompt)
        return [
            TopicGroup(name=name, items=[n for title, n in numbers.items() if title.startswith(prefix)])
            for prefix, name in topics_by_prefix.items()
        ]

    return group


def run(model: FakeModel, max_calls: int = 10, min_saves: int = 3) -> curator.RunReport:
    return curator.run(model, "fake-model", lambda text: unit(5), max_calls=max_calls, min_saves=min_saves)


def counts(conn: psycopg.Connection) -> dict[str, int]:
    return {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in TABLES}


def garden_and_sql(conn: psycopg.Connection) -> None:
    for title in ("Garden tomatoes", "Garden basil", "Garden watering"):
        insert_save(conn, title)
    for title in ("SQL window functions", "SQL query plans", "SQL indexes"):
        insert_save(conn, title)


# --- Checking the model's grouping ---------------------------------------------------------------


def test_clean_grouping_drops_what_cannot_be_stored() -> None:
    items = [SaveItem(id=uuid4(), title=f"s{n}") for n in range(1, 8)]
    groups = [
        TopicGroup(name="Garden", items=[1, 2, 99, 2, 6]),        # unknown number and a repeat dropped
        TopicGroup(name="sql  skills", items=[3]),                # existing topic (case, spaces): any size
        TopicGroup(name="Tiny new topic", items=[4, 5]),         # new, under min_saves: dropped
        TopicGroup(name="Cooking", items=[1, 4, 5, 7]),           # 1 is taken; 4 and 5 are free again
    ]
    decisions = curator_llm.clean_grouping(groups, items, {"sql skills": 7}, min_saves=3)
    result = {(d.name, d.topic_id): d.save_ids for d in decisions}
    assert result == {
        ("Garden", None): [items[0].id, items[1].id, items[5].id],
        ("sql skills", 7): [items[2].id],
        ("Cooking", None): [items[3].id, items[4].id, items[6].id],
    }


def test_clean_note_turns_citations_into_save_ids() -> None:
    items = [SaveItem(id=uuid4(), title="a"), SaveItem(id=uuid4(), title="b")]
    output = TopicNote(
        note="Water daily [1], not weekly [9].", open_questions=[" ", "When?", "a", "b", "c", "d", "e"],
        outdated=[OutdatedItem(item=2, reason="old price"), OutdatedItem(item=7, reason="unknown")],
    )
    result = curator_llm.clean_note(output, items)
    assert result.note == f"Water daily (save {items[0].id}), not weekly ."
    assert result.open_questions == ["When?", "a", "b", "c", "d"]
    assert result.outdated == [(items[1].id, "old price")]


# --- Preview ---------------------------------------------------------------------------------------


def test_preview_calls_no_model_and_writes_nothing(db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    garden_and_sql(db_conn)
    db_conn.execute("INSERT INTO search_misses (query, embedding) VALUES ('ingress', %s::vector), ('ingress?', %s::vector)",
                    (vector_text(unit(9)), vector_text(unit(9))))
    before = counts(db_conn)
    monkeypatch.setattr(curator_llm, "group_saves", lambda *a: pytest.fail("preview called the model"))
    lines = curator.preview(db_conn, max_calls=10, min_saves=3)
    assert counts(db_conn) == before
    text = "\n".join(lines)
    assert "saves without a topic: 6, 6 go to one grouping call" in text
    assert "search miss asked 2 times -> gap: ingress" in text


# --- The real run ----------------------------------------------------------------------------------


def test_run_groups_saves_and_writes_one_note_per_topic(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)
    insert_save(db_conn, "Mechanical keyboard deal")
    model = FakeModel(group=by_prefix(Garden="Balcony garden", SQL="Analytical SQL"))

    report = run(model)

    assert model.calls == ["Grouping", "TopicNote", "TopicNote"]
    assert (report.saves_assigned, report.topics_written, report.llm_calls, report.errors) == (6, 2, 3, [])
    garden = topics.get_topic(db_conn, "balcony garden")
    assert len(garden["saves"]) == 3 and garden["note"].startswith("A note (save ")
    assert garden["open_questions"] == ["Why?"]
    assert db_conn.execute("SELECT count(*) FROM topic_saves").fetchone()[0] == 6
    row = db_conn.execute("SELECT saves_assigned, topics_written, llm_calls, error, finished_at IS NOT NULL"
                          " FROM curator_runs").fetchone()
    assert row == (6, 2, 3, None, True)


def test_second_run_only_rewrites_topics_with_new_saves(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)
    run(FakeModel(group=by_prefix(Garden="Balcony garden", SQL="Analytical SQL")))
    insert_save(db_conn, "Garden chillies")
    model = FakeModel(group=by_prefix(Garden="BALCONY GARDEN"))  # an existing name in other letters

    report = run(model)

    assert model.calls == ["Grouping", "TopicNote"]
    assert report.saves_assigned == 1 and report.topics_written == 1
    assert len(topics.get_topic(db_conn, "Balcony garden")["saves"]) == 4
    assert db_conn.execute("SELECT count(*) FROM topics").fetchone()[0] == 2


def test_the_call_limit_counts_grouping_and_leaves_the_rest_for_later(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)
    for title in ("Bike chain", "Bike tyres", "Bike lights"):
        insert_save(db_conn, title)
    model = FakeModel(group=by_prefix(Garden="Garden", SQL="SQL", Bike="Bike"))

    report = run(model, max_calls=2)

    assert model.calls == ["Grouping", "TopicNote"] and report.llm_calls == 2
    assert db_conn.execute("SELECT count(*) FROM topics WHERE curated_at IS NULL").fetchone()[0] == 2
    later = FakeModel()
    run(later, max_calls=10)
    assert later.calls == ["TopicNote", "TopicNote"]  # nothing left to group; two pending notes
    assert db_conn.execute("SELECT count(*) FROM topics WHERE curated_at IS NULL").fetchone()[0] == 0


def test_a_failed_note_keeps_the_others_and_is_recorded(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)
    for title in ("Bike chain", "Bike tyres", "Bike lights"):
        insert_save(db_conn, title)

    def note(prompt: str) -> TopicNote:
        if prompt.startswith("Topic: SQL"):
            raise RuntimeError("model timeout")
        return TopicNote(note="ok", open_questions=[], outdated=[])

    model = FakeModel(group=by_prefix(Garden="Garden", SQL="SQL", Bike="Bike"), note=note)
    report = run(model)

    assert report.llm_calls == 4 and report.topics_written == 2  # the failed call still counts
    written = dict(db_conn.execute("SELECT name, curated_at IS NOT NULL FROM topics").fetchall())
    assert written == {"Garden": True, "SQL": False, "Bike": True}
    error = db_conn.execute("SELECT error FROM curator_runs").fetchone()[0]
    assert "SQL: RuntimeError: model timeout" in error


def test_a_failed_grouping_is_recorded_and_writes_no_topics(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)

    def broken(prompt: str) -> list[TopicGroup]:
        raise RuntimeError("bad answer")

    report = run(FakeModel(group=broken))
    assert report.llm_calls == 1 and report.saves_assigned == 0
    assert "grouping: RuntimeError: bad answer" in db_conn.execute("SELECT error FROM curator_runs").fetchone()[0]
    assert db_conn.execute("SELECT count(*) FROM topics").fetchone()[0] == 0


def test_too_few_saves_and_no_topics_means_no_grouping_call(db_conn: psycopg.Connection) -> None:
    insert_save(db_conn, "Lonely save")
    model = FakeModel()
    report = run(model)
    assert model.calls == [] and report.llm_calls == 0


def test_saves_left_out_go_to_the_back_of_the_queue(db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    oldest = insert_save(db_conn, "Oldest", days_ago=3)
    middle = insert_save(db_conn, "Middle", days_ago=2)
    newest = insert_save(db_conn, "Newest", days_ago=1)
    monkeypatch.setattr(curator, "GROUP_BATCH", 2)
    assert [i.id for i in curator.unassigned_saves(db_conn, 2)] == [newest, middle]

    run(FakeModel(), min_saves=1)  # nothing fits a topic: both offered saves are stamped
    assert [i.id for i in curator.unassigned_saves(db_conn, 2)][0] == oldest

    run(FakeModel(), min_saves=1)
    offered = {row[0] for row in db_conn.execute("SELECT save_id FROM curator_offers")}
    assert offered == {oldest, middle, newest}


def test_locked_topic_is_not_rewritten_and_costs_no_call(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)
    run(FakeModel(group=by_prefix(Garden="Garden")))
    db_conn.execute("UPDATE topics SET note = 'My own words.', locked = true WHERE name = 'Garden'")
    insert_save(db_conn, "Garden chillies")
    model = FakeModel(group=by_prefix(Garden="Garden"))

    run(model)

    assert model.calls == ["Grouping"]
    note = topics.get_topic(db_conn, "Garden")["note"]
    assert note.startswith("My own words.\n\n- Garden chillies (save ")


# --- Gaps ------------------------------------------------------------------------------------------


def test_outdated_saves_become_one_curator_gap_each_across_runs(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)

    def note(prompt: str) -> TopicNote:
        old = next(int(n) for n, title in re.findall(r"^(\d+)\. (.+?)(?: \(|$)", prompt, re.M) if "watering" in title)
        return TopicNote(note="n", open_questions=[], outdated=[OutdatedItem(item=old, reason="old advice")])

    run(FakeModel(group=by_prefix(Garden="Garden"), note=note))
    insert_save(db_conn, "Garden chillies")
    run(FakeModel(group=by_prefix(Garden="Garden"), note=note))  # the topic is rewritten, sees it again

    rows = db_conn.execute("SELECT kind, client, times_reported, question FROM knowledge_gaps").fetchall()
    assert len(rows) == 1
    kind, client, times, question = rows[0]
    assert (kind, client, times) == ("stale", "curator", 1)
    assert "Garden watering" in question and "old advice" in question


def test_open_gap_close_to_a_topic_save_becomes_a_candidate(db_conn: psycopg.Connection) -> None:
    near = insert_save(db_conn, "Garden tomatoes", unit(1))
    insert_save(db_conn, "Garden basil", unit(2))
    insert_save(db_conn, "Garden watering", unit(3))
    gap_id = db_conn.execute(
        "INSERT INTO knowledge_gaps (question, embedding) VALUES ('How deep a pot for tomatoes?', %s::vector) RETURNING id",
        (vector_text(unit(1)),),
    ).fetchone()[0]
    far_gap = db_conn.execute(
        "INSERT INTO knowledge_gaps (question, embedding) VALUES ('Kubernetes?', %s::vector) RETURNING id",
        (vector_text(unit(40)),),
    ).fetchone()[0]

    report = run(FakeModel(group=by_prefix(Garden="Garden")))

    assert report.gaps_matched == 1
    status = dict((r[0], (r[1], r[2])) for r in db_conn.execute("SELECT id, status, closed_by FROM knowledge_gaps"))
    assert status[gap_id] == ("candidate", near)
    assert status[far_gap] == ("open", None)


def test_repeated_search_misses_become_one_gap(db_conn: psycopg.Connection) -> None:
    db_conn.execute(
        """INSERT INTO search_misses (query, embedding) VALUES
           ('kubernetes ingress', %(a)s::vector), ('kubernetes ingress setup', %(a)s::vector),
           ('sourdough starter', %(b)s::vector)""",
        {"a": vector_text(unit(7)), "b": vector_text(unit(8))},
    )
    report = run(FakeModel())
    assert report.gaps_reported == 1
    gap = db_conn.execute("SELECT id, question, kind, client FROM knowledge_gaps").fetchone()
    assert gap[1:] == ("kubernetes ingress", "missing", "search")
    misses = db_conn.execute("SELECT query, gap_id FROM search_misses ORDER BY id").fetchall()
    assert misses == [("kubernetes ingress", gap[0]), ("kubernetes ingress setup", gap[0]), ("sourdough starter", None)]
    assert run(FakeModel()).gaps_reported == 0  # handled misses are not counted again


# --- Command line ----------------------------------------------------------------------------------


def test_main_preview_groups_and_apply(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    garden_and_sql(db_conn)
    model = FakeModel(group=by_prefix(Garden="Balcony garden"))
    monkeypatch.setattr(curator, "_provider_and_model", lambda: (model, "fake-model"))
    from app import embeddings

    monkeypatch.setattr(embeddings, "embed_query", lambda text: unit(5))

    curator.main([])
    assert "preview" in capsys.readouterr().out and model.calls == []

    curator.main(["--groups"])
    out = capsys.readouterr().out
    assert "Balcony garden (new, 3 saves)" in out and "left without a topic: 3 of 6" in out
    assert db_conn.execute("SELECT count(*) FROM topics").fetchone()[0] == 0

    curator.main(["--apply", "--max-topics", "1"])
    out = capsys.readouterr().out
    assert "saves assigned: 3" in out and "model calls: 1" in out
