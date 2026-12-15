"""One-time merge of duplicates saved before 0.3.0 (the same link saved several times, the same page
screenshotted several times in a row). Nothing is deleted.

From 0.3.0 new duplicates are not created (app/saves.py insert_link, app/dedupe.py), but rows from
before stay. This command:
1. fills `url_key` (app/link_key.py) for every link,
2. groups visible saves that are the same thing:
   - links with the same url_key,
   - screenshots of the same page (app/dedupe.py normalize_url) taken at most
     dedupe.SCREENSHOT_WINDOW_MINUTES after the previous one in the group,
3. in each group keeps one save visible: the oldest one (for links: the oldest one that was processed
   without an error, so a failed first try does not hide a good later one). The others get
   `duplicate_of = <kept save>`: they disappear from search and lists, like a screenshot hidden under
   its link, and come back when the column is cleared.
4. moves the owner's data onto the kept save: tags (union), notes (all of them, joined), status (when
   the kept one is still 'nowy', the furthest status of the others: wykorzystany > przejrzany > archiwum),
   the earliest reminder. References from other tables (feed entries, X bookmarks, knowledge gaps,
   screenshots hidden under a duplicate, the topic when the kept save has none) point to the kept save.
   The hidden rows keep all their own values.

Preview (writes nothing):
    docker compose exec api python -m app.merge_duplicates
Merge for real (one transaction: all or nothing):
    docker compose exec api python -m app.merge_duplicates --apply
Running it again is safe: merged saves are hidden, so they do not form groups any more.
"""

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app import dedupe
from app.link_key import link_key

# How far a status got. The kept save takes the furthest one when its own is still 'nowy'.
STATUS_RANK = {"nowy": 0, "archiwum": 1, "przejrzany": 2, "wykorzystany": 3}

_COLUMNS = "id, source_type, url, url_key, title, created_at, processed_at, error, tags, note, status, remind_at"


@dataclass
class Group:
    """Saves that are the same thing: `keep` stays visible, `hide` go under it."""

    keep: dict[str, Any]
    hide: list[dict[str, Any]] = field(default_factory=list)


def fill_link_keys(conn: psycopg.Connection) -> int:
    """Stores url_key for links that have none or an outdated one. Returns the number of rows changed."""
    rows = conn.execute("SELECT id, url, url_key FROM saves WHERE source_type = 'link'").fetchall()
    changed = 0
    for save_id, url, stored in rows:
        key = link_key(url)
        if key != stored:
            conn.execute("UPDATE saves SET url_key = %s WHERE id = %s", (key, save_id))
            changed += 1
    return changed


def find_groups(conn: psycopg.Connection) -> list[Group]:
    """Groups of visible duplicates: links first, then screenshots. Keys are computed here, so the
    preview works before fill_link_keys has written anything."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"SELECT {_COLUMNS} FROM saves WHERE duplicate_of IS NULL ORDER BY created_at, id")
        rows = cur.fetchall()
    return _link_groups(rows) + _screenshot_groups(rows)


def _link_groups(rows: list[dict[str, Any]]) -> list[Group]:
    by_key: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key = link_key(row["url"]) if row["source_type"] == "link" else None
        if key is not None:
            by_key.setdefault(key, []).append(row)
    groups = []
    for same in by_key.values():
        if len(same) < 2:
            continue
        # The oldest well-processed save; when none was processed, simply the oldest.
        good = [r for r in same if r["processed_at"] is not None and r["error"] is None]
        keep = (good or same)[0]
        groups.append(Group(keep=keep, hide=[r for r in same if r is not keep]))
    return groups


def _screenshot_groups(rows: list[dict[str, Any]]) -> list[Group]:
    window = timedelta(minutes=dedupe.SCREENSHOT_WINDOW_MINUTES)
    # For each page: the open group and the time of its newest screenshot (rows come oldest first).
    open_groups: dict[str, tuple[Group, datetime]] = {}
    groups = []
    for row in rows:
        page = dedupe.normalize_url(row["url"]) if row["source_type"] == "screenshot" else None
        if page is None:
            continue
        current = open_groups.get(page)
        if current is not None and row["created_at"] - current[1] <= window:
            current[0].hide.append(row)
            open_groups[page] = (current[0], row["created_at"])
        else:
            group = Group(keep=row)
            groups.append(group)
            open_groups[page] = (group, row["created_at"])
    return [g for g in groups if g.hide]


def merged_values(group: Group) -> dict[str, Any]:
    """Tags, note, status and reminder the kept save gets from the whole group."""
    members = [group.keep, *group.hide]
    tags: list[str] = []
    for member in members:
        for tag in member["tags"] or []:
            if tag not in tags:
                tags.append(tag)
    notes: list[str] = []
    for member in members:
        note = (member["note"] or "").strip()
        if note and note not in notes:
            notes.append(note)
    status = group.keep["status"]
    if status == "nowy":
        status = max((m["status"] for m in members), key=lambda s: STATUS_RANK.get(s, 0))
    reminders = [m["remind_at"] for m in members if m["remind_at"] is not None]
    return {
        "tags": tags,
        "note": "\n\n".join(notes) or None,
        "status": status,
        "remind_at": min(reminders) if reminders else None,
    }


def merge_group(conn: psycopg.Connection, group: Group) -> None:
    """Hides the group's duplicates under the kept save and moves their data and references to it."""
    keep_id: UUID = group.keep["id"]
    hide_ids: list[UUID] = [row["id"] for row in group.hide]
    values = merged_values(group)
    conn.execute(
        "UPDATE saves SET tags = %s, note = %s, status = %s, remind_at = %s WHERE id = %s",
        (values["tags"], values["note"], values["status"], values["remind_at"], keep_id),
    )
    # `= ANY(%s)` with a Python list = "is one of these ids" (like IN (...)).
    conn.execute("UPDATE saves SET duplicate_of = %s WHERE id = ANY(%s)", (keep_id, hide_ids))
    # Screenshots hidden under a duplicate move to the kept save (a hidden save points at a visible one).
    conn.execute("UPDATE saves SET duplicate_of = %s WHERE duplicate_of = ANY(%s)", (keep_id, hide_ids))
    conn.execute("UPDATE feed_entries SET save_id = %s WHERE save_id = ANY(%s)", (keep_id, hide_ids))
    conn.execute("UPDATE x_bookmark_seen SET save_id = %s WHERE save_id = ANY(%s)", (keep_id, hide_ids))
    conn.execute("UPDATE knowledge_gaps SET save_id = %s WHERE save_id = ANY(%s)", (keep_id, hide_ids))
    conn.execute("UPDATE knowledge_gaps SET closed_by = %s WHERE closed_by = ANY(%s)", (keep_id, hide_ids))
    # A save belongs to at most one topic (unique save_id): the kept save takes a duplicate's topic
    # only when it has none of its own.
    has_topic = conn.execute("SELECT 1 FROM topic_saves WHERE save_id = %s", (keep_id,)).fetchone()
    if has_topic is None:
        conn.execute(
            """UPDATE topic_saves SET save_id = %s
               WHERE save_id = (SELECT ts.save_id FROM topic_saves ts JOIN saves s ON s.id = ts.save_id
                                WHERE ts.save_id = ANY(%s) ORDER BY s.created_at LIMIT 1)""",
            (keep_id, hide_ids),
        )


def run(conn: psycopg.Connection, apply: bool) -> list[Group]:
    """Finds the groups and, with apply=True, merges them. The caller commits."""
    groups = find_groups(conn)
    if apply:
        fill_link_keys(conn)
        for group in groups:
            merge_group(conn, group)
    return groups


def _describe(row: dict[str, Any]) -> str:
    return f"{row['created_at']:%Y-%m-%d %H:%M:%S}  {row['source_type']:<10} {(row['title'] or '-')[:60]}"


def main() -> None:
    from app import db

    parser = argparse.ArgumentParser(description="Merge duplicate saves from before 0.3.0 (nothing is deleted)")
    parser.add_argument("--apply", action="store_true", help="really merge (without it, preview only)")
    args = parser.parse_args()

    with db.connect() as conn:
        groups = run(conn, apply=args.apply)
        for group in groups:
            print(f"\n{group.keep['url']}")
            print(f"  keep  {_describe(group.keep)}")
            for row in group.hide:
                print(f"  hide  {_describe(row)}")
        hidden = sum(len(g.hide) for g in groups)
        print(f"\n{'merged' if args.apply else 'to merge'}: {len(groups)} groups, {hidden} saves hidden")
        if not args.apply:
            print("preview only, nothing written; run again with --apply to merge")


if __name__ == "__main__":
    main()
