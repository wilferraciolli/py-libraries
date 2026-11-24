"""insert_statements: chunks stay within D1's parameter limit, and the SQL runs."""

import pytest

from wiltech_labs_core import D1_MAX_PARAMS, SQLiteDatabase, insert_statements

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_rows_are_chunked_within_the_parameter_limit():
    rows = [(str(i), f"name {i}", i) for i in range(70)]
    statements = insert_statements("people", ("id", "name", "age"), rows)
    assert [len(params) for _, params in statements] == [99, 99, 12]  # 33 rows of 3 per statement
    assert all(len(params) <= D1_MAX_PARAMS for _, params in statements)
    sql, params = statements[-1]
    assert sql == "INSERT INTO people (id, name, age) VALUES (?, ?, ?), (?, ?, ?), (?, ?, ?), (?, ?, ?)"
    assert params[:3] == ("66", "name 66", 66)
    assert insert_statements("people", ("id",), []) == []


def test_names_and_row_widths_are_checked():
    with pytest.raises(ValueError, match="plain SQL name"):
        insert_statements("people; DROP TABLE x", ("id",), [("1",)])
    with pytest.raises(ValueError, match="plain SQL name"):
        insert_statements("people", ("id) VALUES (1); --",), [("1",)])
    with pytest.raises(ValueError, match="2 values for 3 columns"):
        insert_statements("people", ("id", "name", "age"), [("1", "x")])


async def test_the_statements_run_in_a_batch(tmp_path, monkeypatch):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_people.sql").write_text(
        "CREATE TABLE people (id TEXT PRIMARY KEY, name TEXT NOT NULL, age INTEGER);", encoding="utf-8"
    )
    monkeypatch.setenv("MIGRATIONS_DIR", str(migrations))
    db = SQLiteDatabase(str(tmp_path / "bulk.db"))
    rows = [(str(i), f"name {i}", i) for i in range(250)]
    await db.batch(insert_statements("people", ("id", "name", "age"), rows))
    count = await db.fetch_one("SELECT COUNT(*) AS n, SUM(age) AS total FROM people")
    assert (count["n"], count["total"]) == (250, sum(range(250)))
