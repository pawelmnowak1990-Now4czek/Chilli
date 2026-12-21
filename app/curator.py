"""The curator: groups saves into topic notes, turns repeated search misses into knowledge gaps,
and points at open gaps that a topic's saves may answer.

Runs by itself once a night with CURATOR_ENABLED=true (app/curator_schedule.py), or by hand:
    docker compose exec api python -m app.curator                 # preview: no model call, writes nothing
    docker compose exec api python -m app.curator --groups        # one model call, shows proposed topics, writes nothing
    docker compose exec api python -m app.curator --apply         # the real run
    docker compose exec api python -m app.curator --apply --max-topics 50   # e.g. the first run on a big base

One run, in order:
1. Search misses (LOG_SEARCH_MISSES) asked at least twice become a 'missing' gap (client 'search'). No model.
2. Grouping: up to GROUP_BATCH saves without a topic go to the model with the existing topic names;
   it puts them into existing topics or proposes new ones (app/curator_llm.py checks the answer).
3. Notes: every topic that is new or got new saves since its last note gets one model call, most new
   saves first. A locked topic (edited by the owner) is not rewritten: its new saves are listed at the end.
   Saves the model calls out of date become 'stale' gaps (client 'curator'); open gaps close in meaning
   to the topic's saves become 'candidate'.
4. A row in curator_runs with the counts and errors.

Only one run at a time: a run holds a Postgres advisory lock (a named lock that lives as long as the
connection that took it), so a run started by hand while the nightly one works stops at once with a
message instead of writing the same notes twice. A killed run releases the lock with its connection.

CURATOR_MAX_TOPICS caps all model calls of a run, grouping included, failed calls included.
Each topic note is written in its own transaction: a failure leaves the other topics written,
and the failed topic is tried again on the next run.
"""

import argparse
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

import psycopg

from app import curator_llm, db, gaps, topics
from app.config import settings
from app.curator_llm import SaveItem
from app.llm import LLMProvider

log = logging.getLogger(__name__)

# Most saves shown to the model in one grouping call: keeps the prompt within a small local model's
# context (about 25 tokens per save, so roughly 3 000 tokens).
GROUP_BATCH = 120
# Most saves shown when writing one note (the newest ones).
NOTE_SAVES = 40
# A search miss becomes a gap when asked this many times (similar wording counts as the same question).
MISS_REPEATS = 2
# Key of the advisory lock that keeps two runs apart. Any number works, as long as nothing else in this
# database uses the same one.
LOCK_KEY = 7_420_001


class CuratorBusy(RuntimeError):
    """Another curator run holds the lock."""


Embedder = Callable[[str], list[float]]


class CallBudget:
    """Counts model calls against the run's limit. A call counts when it is started, so a failed call
    (which the provider may already have retried and paid for) still uses up the budget."""

    def __init__(self, provider: LLMProvider, limit: int) -> None:
        self.provider = provider
        self.limit = limit
        self.used = 0

    def left(self) -> int:
        return self.limit - self.used

    def take(self) -> LLMProvider:
        if self.left() <= 0:
            raise RuntimeError("model call limit reached")
        self.used += 1
        return self.provider


@dataclass
class RunReport:
    saves_assigned: int = 0
    topics_written: int = 0
    gaps_reported: int = 0
    gaps_matched: int = 0
    llm_calls: int = 0
    errors: list[str] = field(default_factory=list)


# --- Reading what there is to do (no writes, no model) -------------------------------------------


def unassigned_saves(conn: psycopg.Connection, limit: int | None = None) -> list[SaveItem]:
    """Processed saves without a topic, never-offered ones first (newest first), then the ones offered
    longest ago. Hidden duplicates are skipped: their link stands for them."""
    rows = conn.execute(
        """SELECT s.id, coalesce(s.title, ''), coalesce(s.summary, ''), s.tags, s.created_at::date
           FROM saves s
           LEFT JOIN topic_saves ts ON ts.save_id = s.id
           LEFT JOIN curator_offers o ON o.save_id = s.id
           WHERE s.processed_at IS NOT NULL AND s.duplicate_of IS NULL AND ts.save_id IS NULL
           ORDER BY o.offered_at NULLS FIRST, s.created_at DESC, s.id
           LIMIT %s""",
        (GROUP_BATCH if limit is None else limit,),
    ).fetchall()
    return [SaveItem(id=r[0], title=r[1], summary=r[2], tags=list(r[3] or []), created=r[4]) for r in rows]


def count_unassigned(conn: psycopg.Connection) -> int:
    row = conn.execute(
        """SELECT count(*) FROM saves s LEFT JOIN topic_saves ts ON ts.save_id = s.id
           WHERE s.processed_at IS NOT NULL AND s.duplicate_of IS NULL AND ts.save_id IS NULL"""
    ).fetchone()
    assert row is not None
    return row[0]


def existing_topics(conn: psycopg.Connection) -> dict[str, int]:
    """Lower-case name -> id, for checking the model's grouping."""
    return {name.lower(): topic_id for topic_id, name in conn.execute("SELECT id, name FROM topics ORDER BY name")}


def topic_names(conn: psycopg.Connection) -> list[str]:
    return [row[0] for row in conn.execute("SELECT name FROM topics ORDER BY lower(name)")]


def pending_topics(conn: psycopg.Connection) -> list[tuple[int, str, bool, int]]:
    """Topics that need a note: never written, or with saves added since. (id, name, locked, new saves),
    most new saves first."""
    return [
        (r[0], r[1], r[2], r[3])
        for r in conn.execute(
            """SELECT t.id, t.name, t.locked,
                      count(*) FILTER (WHERE t.curated_at IS NULL OR ts.added_at > t.curated_at) AS new_saves
               FROM topics t
               JOIN topic_saves ts ON ts.topic_id = t.id
               JOIN saves s ON s.id = ts.save_id AND s.duplicate_of IS NULL
               GROUP BY t.id
               HAVING count(*) FILTER (WHERE t.curated_at IS NULL OR ts.added_at > t.curated_at) > 0
               ORDER BY new_saves DESC, lower(t.name)"""
        )
    ]


def repeated_misses(conn: psycopg.Connection) -> list[list[tuple[int, str, str]]]:
    """Unhandled search misses grouped by wording (query vectors within gaps.REPEAT_MAX_DISTANCE of the
    group's first miss); only groups asked at least MISS_REPEATS times. Each miss is (id, query, vector)."""
    rows = conn.execute(
        """SELECT id, query, embedding::text FROM search_misses
           WHERE handled_at IS NULL AND embedding IS NOT NULL ORDER BY created_at, id"""
    ).fetchall()
    grouped: set[int] = set()
    groups = []
    for miss_id, query, vector in rows:
        if miss_id in grouped:
            continue
        similar = conn.execute(
            """SELECT id, query, embedding::text FROM search_misses
               WHERE handled_at IS NULL AND embedding IS NOT NULL
                 AND embedding <=> %s::vector <= %s
               ORDER BY created_at, id""",
            (vector, gaps.REPEAT_MAX_DISTANCE),
        ).fetchall()
        group = [(r[0], r[1], r[2]) for r in similar if r[0] not in grouped]
        grouped.update(r[0] for r in group)
        if len(group) >= MISS_REPEATS:
            groups.append(group)
    return groups


def count_never_offered(conn: psycopg.Connection) -> int:
    """Saves without a topic that no grouping call has seen yet. Saves that were offered and fit no
    topic do not count: offering them again alone would cost a model call for the same answer."""
    row = conn.execute(
        """SELECT count(*) FROM saves s
           LEFT JOIN topic_saves ts ON ts.save_id = s.id
           LEFT JOIN curator_offers o ON o.save_id = s.id
           WHERE s.processed_at IS NOT NULL AND s.duplicate_of IS NULL AND ts.save_id IS NULL
             AND o.save_id IS NULL"""
    ).fetchone()
    assert row is not None
    return row[0]


def has_work(conn: psycopg.Connection, min_saves: int) -> bool:
    """Whether a run would do anything new: repeated search misses, saves no grouping call has seen
    (and enough of them to start a topic when there are no topics yet), or topics with new saves.
    The nightly run skips nights without work, so they cost no model call and leave no row."""
    if pending_topics(conn) or repeated_misses(conn):
        return True
    if count_never_offered(conn) == 0:
        return False
    return bool(existing_topics(conn)) or count_unassigned(conn) >= min_saves


def topic_items(conn: psycopg.Connection, topic_id: int, limit: int = NOTE_SAVES) -> list[SaveItem]:
    rows = conn.execute(
        """SELECT s.id, coalesce(s.title, ''), coalesce(s.summary, ''), s.tags, s.created_at::date
           FROM topic_saves ts JOIN saves s ON s.id = ts.save_id
           WHERE ts.topic_id = %s AND s.duplicate_of IS NULL
           ORDER BY s.created_at DESC, s.id
           LIMIT %s""",
        (topic_id, limit),
    ).fetchall()
    return [SaveItem(id=r[0], title=r[1], summary=r[2], tags=list(r[3] or []), created=r[4]) for r in rows]


# --- The steps that write ------------------------------------------------------------------------


def promote_misses(conn: psycopg.Connection) -> int:
    """Repeated misses -> one 'missing' gap each (client 'search'). Returns the number of new gaps."""
    new_gaps = 0
    for group in repeated_misses(conn):
        first_query, first_vector = group[0][1], group[0][2]
        vector = [float(x) for x in first_vector.strip("[]").split(",")]
        gap = gaps.report_gap(conn, first_query[: gaps.MAX_QUESTION_CHARS], vector, client="search",
                              context=f"asked {len(group)} times in search_saves without a close result")
        new_gaps += 0 if gap["repeated"] else 1
        conn.execute(
            "UPDATE search_misses SET handled_at = now(), gap_id = %s WHERE id = ANY(%s)",
            (gap["id"], [m[0] for m in group]),
        )
    return new_gaps


def store_grouping(conn: psycopg.Connection, decisions: list[curator_llm.GroupDecision], offered: list[UUID]) -> int:
    """Creates new topics and assigns saves. Every offered save is stamped in curator_offers, so the
    ones left without a topic go to the back of the queue. Returns the number of saves assigned."""
    assigned = 0
    for decision in decisions:
        topic_id = decision.topic_id
        if topic_id is None:
            # The same name may have been created a moment ago by another decision in this answer.
            topic_id = topics.find_by_name(conn, decision.name) or topics.create_topic(conn, decision.name)
        assigned += topics.add_saves(conn, topic_id, decision.save_ids)
    for save_id in offered:
        conn.execute(
            """INSERT INTO curator_offers (save_id) VALUES (%s)
               ON CONFLICT (save_id) DO UPDATE SET offered_at = now()""",
            (save_id,),
        )
    return assigned


def append_to_locked(conn: psycopg.Connection, topic_id: int) -> None:
    """A locked note keeps the owner's text: the new saves are only listed at its end."""
    rows = conn.execute(
        """SELECT s.id, coalesce(s.title, '')
           FROM topics t JOIN topic_saves ts ON ts.topic_id = t.id JOIN saves s ON s.id = ts.save_id
           WHERE t.id = %s AND s.duplicate_of IS NULL AND (t.curated_at IS NULL OR ts.added_at > t.curated_at)
           ORDER BY s.created_at""",
        (topic_id,),
    ).fetchall()
    lines = "\n".join(f"- {title or '(untitled)'} (save {save_id})" for save_id, title in rows)
    conn.execute(
        """UPDATE topics SET note = CASE WHEN note = '' THEN %(lines)s ELSE note || E'\\n\\n' || %(lines)s END,
                             curated_at = now()
           WHERE id = %(id)s""",
        {"lines": lines, "id": topic_id},
    )


def store_note(
    conn: psycopg.Connection, topic_id: int, result: curator_llm.NoteResult, items: list[SaveItem], embed: Embedder
) -> tuple[int, int]:
    """Writes the note, the curator's 'stale' gaps and the gap matches. Returns (gaps reported, gaps matched)."""
    conn.execute(
        "UPDATE topics SET note = %s, open_questions = %s, curated_at = now() WHERE id = %s",
        (result.note, result.open_questions, topic_id),
    )
    titles = {item.id: item.title for item in items}
    reported = 0
    for save_id, reason in result.outdated:
        question = f"Out of date or contradicted: {titles.get(save_id, '')}: {reason}"
        reported += gaps.report_outdated(conn, save_id, question, embed(question))
    matched = gaps.match_topic_saves(conn, topic_id, settings.gap_match_distance)
    return reported, len(matched)


def write_pending_notes(budget: CallBudget, model: str, embed: Embedder, report: RunReport) -> None:
    with db.connect() as conn:
        pending = pending_topics(conn)
    for topic_id, name, locked, _new in pending:
        try:
            with db.connect() as conn:  # one transaction per topic
                if locked:
                    append_to_locked(conn, topic_id)
                    report.gaps_matched += len(gaps.match_topic_saves(conn, topic_id, settings.gap_match_distance))
                    continue
                if budget.left() <= 0:
                    continue  # stays pending for the next run
                items = topic_items(conn, topic_id)
                current = conn.execute("SELECT note FROM topics WHERE id = %s", (topic_id,)).fetchone()
                result = curator_llm.write_note(budget.take(), model, name, current[0] if current else "", items)
                reported, matched = store_note(conn, topic_id, result, items, embed)
            report.topics_written += 1
            report.gaps_reported += reported
            report.gaps_matched += matched
        except Exception as error:
            log.exception("curator: note for topic %r failed", name)
            report.errors.append(f"{name}: {type(error).__name__}: {error}")


def run(provider: LLMProvider, model: str, embed: Embedder, max_calls: int, min_saves: int) -> RunReport:
    """The real run (--apply and the nightly run). Writes a curator_runs row even when steps fail.
    Raises CuratorBusy, without writing anything, when another run holds the lock."""
    with db.connect() as lock_conn:
        # autocommit: the lock connection only holds the lock, so it should not sit in an open transaction.
        lock_conn.autocommit = True
        got = lock_conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()
        if not got or not got[0]:
            raise CuratorBusy("another curator run is in progress")
        try:
            return _run_unlocked(provider, model, embed, max_calls, min_saves)
        finally:
            lock_conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))


def _run_unlocked(provider: LLMProvider, model: str, embed: Embedder, max_calls: int, min_saves: int) -> RunReport:
    report = RunReport()
    budget = CallBudget(provider, max_calls)
    with db.connect() as conn:
        run_id = conn.execute("INSERT INTO curator_runs DEFAULT VALUES RETURNING id").fetchone()[0]  # type: ignore[index]

    try:
        with db.connect() as conn:
            report.gaps_reported += promote_misses(conn)
    except Exception as error:
        log.exception("curator: search misses failed")
        report.errors.append(f"search misses: {type(error).__name__}: {error}")

    try:
        with db.connect() as conn:
            items = unassigned_saves(conn)
            existing = existing_topics(conn)
            names = topic_names(conn)
        if items and (existing or len(items) >= min_saves) and budget.left() > 0:
            decisions = curator_llm.group_saves(budget.take(), model, items, existing, names, min_saves)
            with db.connect() as conn:
                report.saves_assigned = store_grouping(conn, decisions, [item.id for item in items])
    except Exception as error:
        log.exception("curator: grouping failed")
        report.errors.append(f"grouping: {type(error).__name__}: {error}")

    write_pending_notes(budget, model, embed, report)

    report.llm_calls = budget.used
    with db.connect() as conn:
        conn.execute(
            """UPDATE curator_runs SET finished_at = now(), saves_assigned = %s, topics_written = %s,
                      gaps_reported = %s, gaps_matched = %s, llm_calls = %s, error = %s
               WHERE id = %s""",
            (report.saves_assigned, report.topics_written, report.gaps_reported, report.gaps_matched,
             report.llm_calls, "\n".join(report.errors) or None, run_id),
        )
    return report


# --- Preview and the command line ----------------------------------------------------------------


def preview(conn: psycopg.Connection, max_calls: int, min_saves: int) -> list[str]:
    """What --apply would look at, as lines of text. No model call, no writes."""
    lines = []
    for group in repeated_misses(conn):
        lines.append(f"search miss asked {len(group)} times -> gap: {group[0][1][:80]}")
    unassigned = count_unassigned(conn)
    existing = existing_topics(conn)
    offered = min(unassigned, GROUP_BATCH)
    groups_call = bool(offered) and (bool(existing) or offered >= min_saves)
    lines.append(f"saves without a topic: {unassigned}" + (f", {offered} go to one grouping call" if groups_call else ""))
    pending = pending_topics(conn)
    for _topic_id, name, locked, new_saves in pending:
        lines.append(f"topic {name!r}: {new_saves} new saves" + (" (locked: new saves are only listed)" if locked else ""))
    if groups_call:
        lines.append("topics the grouping creates or extends also get a note (see --groups)")
    notes = sum(1 for p in pending if not p[2])
    lines.append(f"model calls: at most {max_calls} (CURATOR_MAX_TOPICS); known now: "
                 f"{int(groups_call) + notes} ({int(groups_call)} grouping, {notes} notes)")
    return lines


def show_groups(provider: LLMProvider, model: str, min_saves: int) -> list[str]:
    """--groups: one grouping call, its checked proposals as text. Writes nothing; two runs can differ."""
    with db.connect() as conn:
        items = unassigned_saves(conn)
        existing = existing_topics(conn)
        names = topic_names(conn)
    if not items:
        return ["no saves without a topic"]
    titles = {item.id: item.title for item in items}
    decisions = curator_llm.group_saves(provider, model, items, existing, names, min_saves)
    lines = []
    for decision in decisions:
        label = "existing" if decision.topic_id is not None else "new"
        lines.append(f"{decision.name} ({label}, {len(decision.save_ids)} saves)")
        lines += [f"    {titles[save_id][:80]}" for save_id in decision.save_ids]
    left = len(items) - sum(len(d.save_ids) for d in decisions)
    lines.append(f"left without a topic: {left} of {len(items)}")
    return lines


def _provider_and_model() -> tuple[LLMProvider, str]:
    from app.llm import factory

    return factory.get_provider("curator"), settings.curator_model.strip() or factory.text_model()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Group saves into topic notes (preview by default)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="really run (model calls, writes)")
    mode.add_argument("--groups", action="store_true", help="one grouping call, show the proposals, write nothing")
    parser.add_argument("--max-topics", type=int, default=None, help="model call limit for this run")
    args = parser.parse_args(argv)
    max_calls = args.max_topics if args.max_topics is not None else settings.curator_max_topics
    min_saves = settings.curator_min_saves

    if args.groups:
        provider, model = _provider_and_model()
        print("\n".join(show_groups(provider, model, min_saves)))
        return
    if not args.apply:
        with db.connect() as conn:
            print("\n".join(preview(conn, max_calls, min_saves)))
        print("preview; run with --groups to see proposed topics (one model call) or --apply")
        return

    from app import embeddings

    provider, model = _provider_and_model()
    try:
        report = run(provider, model, embeddings.embed_query, max_calls, min_saves)
    except CuratorBusy:
        print("another curator run is in progress (maybe the nightly one); try again when it ends")
        raise SystemExit(1) from None
    print(f"saves assigned: {report.saves_assigned}, notes written: {report.topics_written}, "
          f"gaps reported: {report.gaps_reported}, gaps matched: {report.gaps_matched}, "
          f"model calls: {report.llm_calls}")
    for error in report.errors:
        print(f"error: {error}")


if __name__ == "__main__":
    main()
