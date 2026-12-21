"""Step 6: MCP queries on a real Postgres, with hand-set vectors."""

from uuid import UUID, uuid4

import psycopg
import pytest

from app import search


def vec(position: int) -> list[float]:
    """A 384-vector with a one in a single position: different positions = a completely different "meaning"."""
    v = [0.0] * 384
    v[position] = 1.0
    return v


def insert(conn: psycopg.Connection, title: str, content: str, vector: list[float], days_ago: int = 0) -> UUID:
    save_id = uuid4()
    conn.execute(
        """INSERT INTO saves (id, source_type, title, summary, content_text, embedding, created_at, processed_at)
           VALUES (%s, 'link', %s, '', %s, %s::vector, now() - make_interval(days => %s), now())""",
        (save_id, title, content, "[" + ",".join(map(str, vector)) + "]", days_ago),
    )
    return save_id


def test_slowo_kluczowe_i_sens_sumuja_sie(db_conn: psycopg.Connection) -> None:
    both = insert(db_conn, "Funkcje okna", "ROW_NUMBER w SQL", vec(0))
    only_words = insert(db_conn, "Inny temat", "też wspomina ROW_NUMBER", vec(5))
    only_meaning = insert(db_conn, "Numerowanie wierszy", "partycje i kolejność", vec(0))

    results = search.search_saves(db_conn, "ROW_NUMBER", vec(0), limit=10)

    ids = [r["id"] for r in results]
    assert ids[0] == str(both)  # high on both lists
    assert str(only_words) in ids and str(only_meaning) in ids
    assert "content_text" not in results[0]  # lists without the full text


def test_filtr_statusu(db_conn: psycopg.Connection) -> None:
    used = insert(db_conn, "SQL", "ROW_NUMBER", vec(0))
    insert(db_conn, "SQL 2", "ROW_NUMBER", vec(0))
    search.set_status(db_conn, used, "wykorzystany")

    results = search.search_saves(db_conn, "ROW_NUMBER", vec(0), status="wykorzystany")
    assert [r["id"] for r in results] == [str(used)]


def test_get_save_z_pelnym_tekstem(db_conn: psycopg.Connection) -> None:
    save_id = insert(db_conn, "Tytuł", "Pełny tekst", vec(1))
    row = search.get_save(db_conn, save_id)
    assert row is not None
    assert row["content_text"] == "Pełny tekst" and row["id"] == str(save_id)
    assert search.get_save(db_conn, uuid4()) is None


def test_list_recent_tylko_z_ostatnich_dni(db_conn: psycopg.Connection) -> None:
    new = insert(db_conn, "Nowy", "x", vec(1), days_ago=1)
    insert(db_conn, "Stary", "x", vec(1), days_ago=30)
    assert [r["id"] for r in search.list_recent(db_conn, days=7)] == [str(new)]


def test_set_status_i_notatka(db_conn: psycopg.Connection) -> None:
    save_id = insert(db_conn, "T", "x", vec(1))
    assert search.set_status(db_conn, save_id, "przejrzany", note="przyda się do raportu") is True
    assert db_conn.execute("SELECT status, note FROM saves WHERE id = %s", (save_id,)).fetchone() == (
        "przejrzany", "przyda się do raportu"
    )
    assert search.set_status(db_conn, uuid4(), "przejrzany") is False
    with pytest.raises(ValueError):
        search.set_status(db_conn, save_id, "usuniety")


# --- Filters (docs/dev/42-search-filters.md) ---


def described(conn: psycopg.Connection, save_id: UUID, **columns: object) -> None:
    """Sets columns the processing step would fill (kind, tags, source_type, created_at...)."""
    for column, value in columns.items():
        conn.execute(f"UPDATE saves SET {column} = %s WHERE id = %s", (value, save_id))


def rate(conn: psycopg.Connection, save_id: UUID, project: str, score: int) -> None:
    project_id = conn.execute(
        """INSERT INTO projects (name) VALUES (%s)
           ON CONFLICT DO NOTHING RETURNING id""", (project,)
    ).fetchone()
    if project_id is None:
        project_id = conn.execute("SELECT id FROM projects WHERE name = %s", (project,)).fetchone()
    conn.execute("INSERT INTO save_projects (save_id, project_id, score, reason) VALUES (%s, %s, %s, '')",
                 (save_id, project_id[0], score))


def found(conn: psycopg.Connection, **filters: object) -> list[str]:
    return [r["id"] for r in search.search_saves(conn, "ROW_NUMBER", vec(0), **filters)]  # type: ignore[arg-type]


def test_filtr_rodzaju(db_conn: psycopg.Connection) -> None:
    tool = insert(db_conn, "Narzędzie SQL", "ROW_NUMBER", vec(0))
    article = insert(db_conn, "Artykuł SQL", "ROW_NUMBER", vec(0))
    described(db_conn, tool, kind="narzędzie")
    described(db_conn, article, kind="artykuł")
    assert found(db_conn, kind="narzędzie") == [str(tool)]


def test_filtr_zrodla(db_conn: psycopg.Connection) -> None:
    link = insert(db_conn, "Link", "ROW_NUMBER", vec(0))
    shot = insert(db_conn, "Zrzut", "ROW_NUMBER", vec(0))
    described(db_conn, shot, source_type="screenshot")
    assert found(db_conn, source_type="screenshot") == [str(shot)]
    assert found(db_conn, source_type="link") == [str(link)]


def test_filtr_tagu_bez_wielkosci_liter_i_hasha(db_conn: psycopg.Connection) -> None:
    tagged = insert(db_conn, "Z tagiem", "ROW_NUMBER", vec(0))
    insert(db_conn, "Bez tagu", "ROW_NUMBER", vec(0))
    described(db_conn, tagged, tags=["sql", "okna"])
    assert found(db_conn, tag="SQL") == [str(tagged)]
    assert found(db_conn, tag="#okna") == [str(tagged)]
    assert found(db_conn, tag="python") == []


def test_filtr_projektu_i_min_score(db_conn: psycopg.Connection) -> None:
    strong = insert(db_conn, "Mocny", "ROW_NUMBER", vec(0))
    weak = insert(db_conn, "Słaby", "ROW_NUMBER", vec(0))
    other = insert(db_conn, "Inny projekt", "ROW_NUMBER", vec(0))
    rate(db_conn, strong, "Raporty", 9)
    rate(db_conn, weak, "Raporty", 3)
    rate(db_conn, other, "Ogród", 9)
    assert set(found(db_conn, project="raporty")) == {str(strong), str(weak)}
    assert found(db_conn, project="Raporty", min_score=7) == [str(strong)]


def test_filtr_dni(db_conn: psycopg.Connection) -> None:
    fresh = insert(db_conn, "Świeży", "ROW_NUMBER", vec(0), days_ago=2)
    insert(db_conn, "Stary", "ROW_NUMBER", vec(0), days_ago=30)
    assert found(db_conn, days=7) == [str(fresh)]


def test_filtr_zakresu_dat_wlacznie(db_conn: psycopg.Connection) -> None:
    first = insert(db_conn, "Pierwszy", "ROW_NUMBER", vec(0))
    last = insert(db_conn, "Ostatni", "ROW_NUMBER", vec(0))
    outside = insert(db_conn, "Poza", "ROW_NUMBER", vec(0))
    # Times in the owner's zone (Europe/Warsaw by default): the edges of both days count.
    described(db_conn, first, created_at="2026-03-01 00:00:00+01")
    described(db_conn, last, created_at="2026-03-10 23:59:00+01")
    described(db_conn, outside, created_at="2026-03-11 00:00:00+01")
    assert set(found(db_conn, since="2026-03-01", until="2026-03-10")) == {str(first), str(last)}
    assert found(db_conn, since="2026-03-11") == [str(outside)]
    assert found(db_conn, until="2026-02-28") == []


def test_polaczenie_filtrow(db_conn: psycopg.Connection) -> None:
    match = insert(db_conn, "Pasuje", "ROW_NUMBER", vec(0), days_ago=2)
    wrong_kind = insert(db_conn, "Zły rodzaj", "ROW_NUMBER", vec(0), days_ago=2)
    too_old = insert(db_conn, "Za stary", "ROW_NUMBER", vec(0), days_ago=20)
    no_project = insert(db_conn, "Bez projektu", "ROW_NUMBER", vec(0), days_ago=2)
    for save_id in (match, wrong_kind, too_old, no_project):
        described(db_conn, save_id, kind="narzędzie")
    described(db_conn, wrong_kind, kind="artykuł")
    for save_id in (match, wrong_kind, too_old):
        rate(db_conn, save_id, "X", 6)
    assert found(db_conn, kind="narzędzie", project="X", days=7) == [str(match)]


def test_filtr_dziala_przed_limitem_list(db_conn: psycopg.Connection) -> None:
    # 60 saves closer to the query on both lists (title and vector), none of them a tool. The tool
    # ranks below all of them, so a filter applied after LIMIT 50 would lose it.
    for n in range(60):
        insert(db_conn, f"ROW_NUMBER {n}", "ROW_NUMBER ROW_NUMBER ROW_NUMBER", vec(0))
    tool = insert(db_conn, "Inne", "wspomina ROW_NUMBER raz, w długim tekście o czymś innym", vec(7))
    described(db_conn, tool, kind="narzędzie", status="przejrzany")
    assert found(db_conn, kind="narzędzie") == [str(tool)]
    assert found(db_conn, status="przejrzany") == [str(tool)]


def test_filtr_sprawdza_link_gdy_trafia_ukryty_zrzut(db_conn: psycopg.Connection) -> None:
    link = insert(db_conn, "Link", "bez słowa kluczowego", vec(9))
    shot = insert(db_conn, "Zrzut", "ROW_NUMBER", vec(0))
    described(db_conn, link, kind="narzędzie")
    described(db_conn, shot, duplicate_of=link, kind="artykuł")
    assert found(db_conn, kind="narzędzie") == [str(link)]
    assert found(db_conn, kind="artykuł") == []


def test_bez_filtrow_jak_dawniej(db_conn: psycopg.Connection) -> None:
    a = insert(db_conn, "A", "ROW_NUMBER", vec(0))
    b = insert(db_conn, "B", "ROW_NUMBER", vec(0), days_ago=400)
    described(db_conn, b, kind="inne", source_type="text", status="archiwum")
    assert set(found(db_conn)) == {str(a), str(b)}


@pytest.mark.parametrize(
    ("filters", "message"),
    [
        ({"kind": "tool"}, "unknown kind 'tool'"),
        ({"source_type": "video"}, "unknown source_type"),
        ({"project": "Nie ma"}, "no such project 'Nie ma'"),
        ({"min_score": 7}, "min_score needs project"),
        ({"project": "P", "min_score": 11}, "between 1 and 10"),
        ({"days": 0}, "days must be at least 1"),
        ({"since": "1 marca"}, "since must be a date"),
        ({"until": "2026-13-01"}, "until must be a date"),
    ],
)
def test_zle_filtry_to_czytelny_blad(db_conn: psycopg.Connection, filters: dict[str, object], message: str) -> None:
    db_conn.execute("INSERT INTO projects (name) VALUES ('P')")
    with pytest.raises(ValueError, match=message):
        found(db_conn, **filters)


def test_rodzaje_zgodne_z_modelem() -> None:
    from app import vision

    assert search.KINDS == vision.Kind.__args__  # type: ignore[attr-defined]


def test_unknown_status_is_an_error_not_an_empty_list(db_conn: psycopg.Connection) -> None:
    """The stored statuses are Polish: status="new" would otherwise look like "nothing was saved"."""
    insert(db_conn, "a", "a", vec(0))
    with pytest.raises(ValueError, match="unknown status 'new'"):
        search.search_saves(db_conn, "a", vec(0), status="new")
    with pytest.raises(ValueError, match="unknown status 'new'"):
        search.list_recent(db_conn, status="new")
