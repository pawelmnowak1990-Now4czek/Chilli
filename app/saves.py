"""Queries on the `saves` table. All SQL about saves is kept in this one file."""

from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from app.link_key import link_key
from app.search import _jsonable
from app.vision import SaveAnalysis


def _storable(text: str | None) -> str | None:
    """The text without U+0000: a Postgres text column refuses that character, and copied text or a
    broken page sometimes contains it. Nothing readable is lost, and the save is not."""
    return text.replace("\x00", "") if text else text


def insert_capture(
    conn: psycopg.Connection,
    save_id: UUID,
    source_type: str,
    image_path: str | None = None,
    url: str | None = None,
    content_text: str | None = None,
    title: str | None = None,
    page_text: str | None = None,
) -> None:
    """Adds a freshly accepted save. For selected text (source_type 'text') the content and page
    title are known right away; the model later replaces the title with its own. The model's fields
    (title, summary...) stay empty, and `processed_at` = NULL means "waiting to be processed" (step 4).

    A link from the browser extension may come with the page text the browser sees (`page_text`) and
    its title. They wait in the row: processing uses them only when the server cannot fetch the page
    itself, and a successful fetch overwrites page_text with the fetched copy (mark_processed).

    `%s` are parameter placeholders: psycopg inserts the values safely, without gluing SQL text together,
    so no address or file name can change the query (protection against SQL injection).

    Links also get `url_key` (app/link_key.py), the key insert_link looks them up by.
    """
    key = link_key(url) if source_type == "link" else None
    conn.execute(
        """
        INSERT INTO saves (id, source_type, image_path, url, content_text, title, url_key, page_text)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (save_id, source_type, image_path, url, _storable(content_text), _storable(title), key, _storable(page_text)),
    )


def insert_link(
    conn: psycopg.Connection, url: str, page_text: str | None = None, title: str | None = None
) -> tuple[UUID, bool]:
    """Saves a link, or returns the save that already holds the same link (same url_key).

    Returns (save id, whether it needs processing):
    - new link: (new id, True);
    - already saved and processed, or still waiting to be processed: (that id, False), nothing changes;
    - already saved but its processing failed: the error is cleared and (that id, True), so saving
      the link again is how the owner retries it. Page text and title sent with the retry replace the
      stored ones (the earlier failure is often exactly the page the server could not fetch);
      `coalesce` keeps the stored ones when the retry sends none.

    `page_text` and `title` (browser extension, optional) are stored only for a new save or a retry:
    a save that is processed or still waiting is left as it is.

    Two saves of the same link at the same moment (a double tap, the phone and the extension at once)
    would both miss each other in the lookup and both insert. pg_advisory_xact_lock makes the second
    one wait until the first transaction commits; then it finds the first row. The lock is on a number,
    so the key is hashed (hashtextextended); the lock is released at the end of the transaction.
    """
    key = link_key(url)
    with conn.transaction():
        if key is not None:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"link:{key}",))
            existing = _find_link(conn, key)
            if existing is not None:
                save_id, error = existing
                if error is None:
                    return save_id, False
                conn.execute(
                    """UPDATE saves SET error = NULL,
                           page_text = coalesce(%s, page_text), title = coalesce(%s, title)
                       WHERE id = %s""",
                    (_storable(page_text), _storable(title), save_id),
                )
                return save_id, True
        save_id = uuid4()
        insert_capture(conn, save_id, source_type="link", url=url, title=title, page_text=page_text)
    return save_id, True


def _find_link(conn: psycopg.Connection, key: str) -> tuple[UUID, str | None] | None:
    """The oldest visible link save with this key: (id, error), or None.

    Links saved before 0.3.0 have no url_key until `python -m app.merge_duplicates --apply` runs.
    They are compared here by computing the key in Python (a few thousand short rows at most),
    and a match gets its url_key stored, so the next lookup finds it by the index.
    """
    row = conn.execute(
        """SELECT id, error FROM saves
           WHERE source_type = 'link' AND url_key = %s AND duplicate_of IS NULL
           ORDER BY created_at LIMIT 1""",
        (key,),
    ).fetchone()
    if row is not None:
        return row[0], row[1]
    unkeyed = conn.execute(
        """SELECT id, url, error FROM saves
           WHERE source_type = 'link' AND url_key IS NULL AND url IS NOT NULL AND duplicate_of IS NULL
           ORDER BY created_at"""
    ).fetchall()
    for save_id, url, error in unkeyed:
        if link_key(url) == key:
            conn.execute("UPDATE saves SET url_key = %s WHERE id = %s", (key, save_id))
            return save_id, error
    return None


def get_save(conn: psycopg.Connection, save_id: UUID) -> dict[str, Any] | None:
    """One save as a dict {column: value}, or None when there is no such id."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT id, source_type, image_path, url, title, content_text, page_text, processed_at
               FROM saves WHERE id = %s""",
            (save_id,),
        )
        return cur.fetchone()


def list_pending(conn: psycopg.Connection) -> list[UUID]:
    """Screenshots, links and selections waiting to be processed: no processed_at and no error.

    Rows with an error are skipped on purpose, so a restart does not pay again and again for the same
    failed save. To retry: clear the error column (see docs/dev/04-przetwarzanie.md).
    """
    rows = conn.execute(
        """
        SELECT id FROM saves
        WHERE source_type IN ('screenshot', 'link', 'text') AND processed_at IS NULL AND error IS NULL
        ORDER BY created_at
        """
    ).fetchall()
    return [row[0] for row in rows]


def list_failed(conn: psycopg.Connection, limit: int = 20) -> list[dict[str, Any]]:
    """Saves whose processing failed (`error` set), newest first.

    Hidden duplicates are left out: their content lives in the save they duplicate, so retrying
    them would only spend a model call on a row nobody sees."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT id, created_at, source_type, url, title, error FROM saves
               WHERE error IS NOT NULL AND duplicate_of IS NULL
               ORDER BY created_at DESC
               LIMIT %s""",
            (limit,),
        )
        return [_jsonable(row) for row in cur.fetchall()]


def claim_retry(conn: psycopg.Connection, save_id: UUID) -> bool:
    """Clears the error of a failed, visible save so it can be processed again. Returns False when
    the save does not exist, has no error or is a hidden duplicate (see retry_refusal for why).

    Checking and clearing in one UPDATE means two retries of the same save at once cannot both
    win: the second finds the error already gone. With the error cleared and processed_at empty,
    the save is also picked up by list_pending if the service restarts before the retry runs."""
    row = conn.execute(
        """UPDATE saves SET error = NULL
           WHERE id = %s AND error IS NOT NULL AND duplicate_of IS NULL
           RETURNING id""",
        (save_id,),
    ).fetchone()
    return row is not None


def retry_refusal(conn: psycopg.Connection, save_id: UUID) -> str:
    """Why claim_retry refused this save, as a message for the person or AI that asked."""
    row = conn.execute("SELECT error, duplicate_of FROM saves WHERE id = %s", (save_id,)).fetchone()
    if row is None:
        return f"no save {save_id}"
    if row[1] is not None:
        return f"save {save_id} is a hidden duplicate of {row[1]}; retry that save instead"
    return f"save {save_id} has no processing error (or a retry is already running); nothing to retry"


def mark_processed(
    conn: psycopg.Connection,
    save_id: UUID,
    analysis: SaveAnalysis,
    embedding: list[float],
    image_path: str | None = None,
    page_text: str | None = None,
) -> None:
    """Stores the analysis result. The vector is passed as text '[0.1,0.2,...]' and cast to the vector
    type in the database (`::vector`), so no extra library is needed.
    `coalesce(new, old)` = take the new value, and when it is NULL keep the old one (e.g. the URL from
    the phone, or the page copy from an earlier run when the page did not answer this time)."""
    vector_text = "[" + ",".join(str(x) for x in embedding) + "]"
    conn.execute(
        """
        UPDATE saves SET
            title = %s, summary = %s, kind = %s, tags = %s,
            source_app = %s, url = coalesce(url, %s), content_text = %s,
            embedding = %s::vector, image_path = coalesce(%s, image_path),
            page_text = coalesce(%s, page_text),
            processed_at = now(), error = NULL
        WHERE id = %s
        """,
        (
            _storable(analysis.title), _storable(analysis.summary), analysis.kind,
            [_storable(tag) for tag in analysis.tags],
            _storable(analysis.source_app), _storable(analysis.url), _storable(analysis.content_text),
            vector_text, image_path, _storable(page_text), save_id,
        ),
    )


def mark_error(conn: psycopg.Connection, save_id: UUID, message: str) -> None:
    """Records what went wrong, cut to 1000 characters so the row does not fill up."""
    conn.execute("UPDATE saves SET error = %s WHERE id = %s", (_storable(message[:1000]), save_id))
