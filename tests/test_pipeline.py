import os
from datetime import date
from pathlib import Path

import psycopg
import pytest

from app.load import load
from app.scrape import parse_advice

RAW = {
    "url": "https://www.gov.uk/foreign-travel-advice/exampleland",
    "country": "Exampleland",
    "updated": "\n  22 December 2026 ",
    "latest_update": "\n Updated entry\n requirements ",
    "warnings": ["\n Advises against all travel to parts. ", "Second warning."],
}


def make(n, day=1, warnings=""):
    return {"source_id": f"c{n}", "country": f"Country {n}", "updated_on": date(2026, 12, day),
            "latest_update": "Text", "warnings": warnings}


@pytest.fixture
def conn():
    """A throwaway schema, so tests never touch the real tables."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS test_run CASCADE")
        c.execute("CREATE SCHEMA test_run")
        c.execute("SET search_path TO test_run")
        for file in sorted(Path("sql").glob("*.sql")):
            c.execute(file.read_text())
        yield c
        c.execute("DROP SCHEMA test_run CASCADE")


def run(conn, rows):
    run_id = conn.execute(
        "INSERT INTO pipeline_runs DEFAULT VALUES RETURNING run_id").fetchone()[0]
    return load(conn, run_id, rows)


def test_parse_advice():
    assert parse_advice(RAW) == {
        "source_id": "exampleland", "country": "Exampleland",
        "updated_on": date(2026, 12, 22), "latest_update": "Updated entry requirements",
        "warnings": "Advises against all travel to parts. | Second warning."}


def test_parse_fails_loudly_when_date_is_missing():
    with pytest.raises(Exception):
        parse_advice({**RAW, "updated": None})


def test_second_identical_load_changes_nothing(conn):
    rows = [make(i) for i in range(10)]
    assert run(conn, rows)["inserted"] == 10
    second = run(conn, rows)
    assert (second["inserted"], second["changed"], second["unchanged"]) == (0, 0, 10)


def test_new_changed_and_removed(conn):
    run(conn, [make(i) for i in range(10)])
    result = run(conn, [make(0, day=5)] + [make(i) for i in range(1, 9)] + [make(99)])
    assert (result["inserted"], result["changed"], result["removed"]) == (1, 1, 1)
    old, new = conn.execute(
        """SELECT old_data->>'updated_on', new_data->>'updated_on'
           FROM travel_advice_changes WHERE change_type = 'changed'""").fetchone()
    assert (old, new) == ("2026-12-01", "2026-12-05")


def test_new_warning_is_a_change(conn):
    run(conn, [make(i) for i in range(10)])
    result = run(conn, [make(0, warnings="Advises against all travel")]
                 + [make(i) for i in range(1, 10)])
    assert result["changed"] == 1


def test_removed_country_can_return(conn):
    rows = [make(i) for i in range(10)]
    run(conn, rows)
    run(conn, rows[:9])
    assert run(conn, rows)["changed"] == 1


def test_partial_scrape_is_rejected(conn):
    run(conn, [make(i) for i in range(10)])
    with pytest.raises(ValueError):
        run(conn, [make(i) for i in range(5)])
    assert conn.execute(
        "SELECT count(*) FROM travel_advice WHERE is_active").fetchone()[0] == 10
