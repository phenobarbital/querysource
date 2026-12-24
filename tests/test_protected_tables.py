"""Unit tests for querysource.interfaces.protected_tables (FEAT-185, TASK-963)."""
import logging

import pytest

from querysource.interfaces.protected_tables import (
    ProtectedTableError,
    ensure_sql_writable,
    ensure_table_writable,
)

REJECTED = [
    "INSERT INTO public.datasources(name) VALUES (1)",
    'UPDATE "public"."datasources" SET a=1',
    "DELETE FROM Public.DataSources",
    "WITH x AS (DELETE FROM datasources RETURNING *) SELECT * FROM x",
    "SELECT 1 INTO datasources",
    "TRUNCATE datasources",
    "ALTER TABLE datasources ADD x int",
    "CREATE VIEW v AS SELECT * FROM datasources",
    "insert/**/into/**/public./**/datasources values(1)",
    'INSERT INTO U&"d\\0061tasources" VALUES (1)',
]
ALLOWED = [
    "SELECT * FROM public.datasources",
    "SELECT updated_at, created_at FROM datasources",
    "INSERT INTO my_datasources VALUES (1)",
    "UPDATE troc.stores SET a = 1",
    {"collection": "datasources", "insert": 1},
    None,
]


def _rejections(caplog: pytest.LogCaptureFixture) -> list:
    """Return the messages of the rejection records."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Protected table write rejected")
    ]


@pytest.mark.parametrize("sql", REJECTED)
def test_sql_rejects_writes(sql, caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(ProtectedTableError) as exc:
        ensure_sql_writable(sql, source="t")
    assert exc.value.code == 403
    messages = _rejections(caplog)
    assert len(messages) == 1
    assert sql not in messages[0]
    assert sql not in str(exc.value)


@pytest.mark.parametrize("sql", ALLOWED)
def test_sql_allows(sql):
    ensure_sql_writable(sql, source="t")


@pytest.mark.parametrize(
    "schema,table",
    [
        (None, "datasources"),
        ("", "DataSources"),
        ('"public"', '"datasources"'),
        ("navigator", "public.datasources"),
        ("navigator.public", "datasources"),
        ("public", "x; drop"),
        ("public", 'a"b'),
    ],
)
def test_table_rejects(schema, table, caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(ProtectedTableError) as exc:
        ensure_table_writable(schema, table, source="t")
    assert exc.value.code == 403
    assert len(_rejections(caplog)) == 1


@pytest.mark.parametrize("schema,table", [("troc", "datasources"), ("public", "stores")])
def test_table_allows(schema, table):
    ensure_table_writable(schema, table, source="t")
