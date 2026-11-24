"""
Many rows into one table as few statements as D1 allows: a multi-row `INSERT ... VALUES (...), (...)`
per chunk, each chunk within D1's 100 bound parameters per statement. For `batch()`, which runs them
atomically, so an import of a few hundred rows is a few dozen statements instead of hundreds (a
Worker may make only so many queries per request).
"""

import re
from typing import Any, Sequence

from wiltech_labs_core.database.database import Statement

D1_MAX_PARAMS = 100
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def insert_statements(
        table: str,
        columns: Sequence[str],
        rows: Sequence[Sequence[Any]],
        max_params: int = D1_MAX_PARAMS,
) -> list[Statement]:
    """`INSERT INTO table (columns) VALUES ...` for every row, chunked so no statement binds more
    than `max_params` values. Table and column names are checked (they can't be bound)."""
    for name in (table, *columns):
        if not _NAME.match(name):
            raise ValueError(f"not a plain SQL name: {name!r}")
    if not columns:
        raise ValueError("insert_statements needs at least one column")
    if len(columns) > max_params:
        raise ValueError(f"{len(columns)} columns is more than {max_params} parameters")
    per_statement = max_params // len(columns)
    placeholders = "(" + ", ".join("?" for _ in columns) + ")"
    statements: list[Statement] = []
    for start in range(0, len(rows), per_statement):
        chunk = rows[start:start + per_statement]
        params: list[Any] = []
        for row in chunk:
            if len(row) != len(columns):
                raise ValueError(f"a row has {len(row)} values for {len(columns)} columns")
            params.extend(row)
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES {', '.join(placeholders for _ in chunk)}"
        statements.append((sql, tuple(params)))
    return statements
