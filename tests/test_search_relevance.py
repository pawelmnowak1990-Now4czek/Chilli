"""Does search find the right save? Twenty questions with a known answer, on the demo data.

The other search tests check rules (filters, ties, duplicates) with hand-made vectors. This one uses the
real embedding model and the real query, the way an assistant asks: in other words than the save uses,
sometimes in another language. A change of the search, the model or the embedded text that makes the
answers worse fails here.

Measured on 28.12.2026: 16 of 20 first, 20 of 20 in the first three. The floors sit one under that, so a
small shuffle passes and a real loss does not.
Print the ranking of every question with: pytest tests/test_search_relevance.py -s
"""

from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from app import demo_seed, embeddings, search

CACHE = Path(__file__).resolve().parent.parent / ".cache" / "models"

# (question, start of the title of the save that answers it)
QUESTIONS = [
    ("how to keep plants watered while I am on holiday", "Self-watering planter"),
    ("watering plants while away", "Self-watering planter"),
    ("which tomato varieties fit a small balcony", "Growing tomatoes in pots"),
    ("automatic irrigation I can buy", "Drip irrigation"),
    ("why does my basil go to flower", "Basil keeps flowering"),
    ("moon phases and sowing seeds", "Does planting by the moon"),
    ("get only the latest order of each customer", "Window functions"),
    ("running total in SQL", "Window functions"),
    ("my query is slow, how do I read the plan", "EXPLAIN ANALYZE cheat sheet"),
    ("tool that draws a query plan", "explain.dalibo.com"),
    ("load only new rows into the warehouse", "Incremental"),
    ("how should I price my app", "Pricing page teardown"),
    ("what size should Mac App Store images be", "App Store screenshot sizes"),
    ("visitor statistics without a cookie banner", "Plausible"),
    ("what to do in the week I launch", "Launch week checklist"),
    ("message asking people to test an early version", "A short email to recruit"),
    ("wireless keyboard", "Low-profile mechanical keyboard"),
    ("jak podlewać rośliny podczas urlopu", "Self-watering planter"),
    ("jak czytać plan zapytania w Postgresie", "EXPLAIN ANALYZE cheat sheet"),
    ("ile kosztuje aplikacja, układ cennika", "Pricing page teardown"),
]


@pytest.fixture
def demo(db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> Iterator[psycopg.Connection]:
    monkeypatch.setattr(embeddings.settings, "embedding_cache_dir", str(CACHE))
    demo_seed.seed(db_conn, embeddings.embed_passage)
    yield db_conn


def test_search_finds_the_right_save(demo: psycopg.Connection) -> None:
    titles = [row[0] for row in demo.execute("SELECT title FROM saves").fetchall()]
    positions = []
    for question, answer in QUESTIONS:
        assert sum(title.startswith(answer) for title in titles) == 1, f"not one demo save starts with {answer!r}"
        found = search.search_saves(demo, question, embeddings.embed_query(question), limit=len(titles))
        position = next((i for i, row in enumerate(found, start=1) if row["title"].startswith(answer)), None)
        positions.append(position)
        print(f"{position}  {question}")

    first = sum(position == 1 for position in positions)
    top_three = sum(position is not None and position <= 3 for position in positions)
    print(f"first: {first}, in the first three: {top_three}, of {len(QUESTIONS)}")
    assert top_three >= 19
    assert first >= 15
