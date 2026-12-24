from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from querysource import db_roles
from querysource.db_roles import DBRole
from querysource.exceptions import OutputError
from querysource.outputs.tables.TableOutput import postgres
from querysource.outputs.tables.TableOutput.postgres import PgOutput
from querysource.outputs.tables.TableOutput.table import TableOutput


def _output_with_constraints(constraints):
    output = object.__new__(PgOutput)
    output._engine = MagicMock()
    output.logger = MagicMock()
    connection = output._engine.begin.return_value.__enter__.return_value
    connection.execute.return_value.all.return_value = constraints
    return output, connection


def _statements(connection):
    return [str(call.args[0]) for call in connection.execute.call_args_list]


def test_matching_primary_key_is_reused_for_upsert():
    output, connection = _output_with_constraints([("p", ["id"])])

    output.ensure_upsert_constraint("public", "customers", ["id"])

    assert len(connection.execute.call_args_list) == 1
    assert "pg_constraint" in _statements(connection)[0]
    output.logger.warning.assert_not_called()


def test_matching_unique_constraint_is_reused_for_upsert():
    output, connection = _output_with_constraints([("u", ["external_id"])])

    output.ensure_upsert_constraint("public", "customers", ["external_id"])

    assert len(connection.execute.call_args_list) == 1
    output.logger.warning.assert_not_called()


def test_matching_composite_constraint_is_reused_regardless_of_column_order():
    output, connection = _output_with_constraints(
        [("u", ["external_id", "source"])]
    )

    output.ensure_upsert_constraint(
        "public", "customers", ["source", "external_id"]
    )

    assert len(connection.execute.call_args_list) == 1


def test_new_table_without_primary_key_creates_configured_primary_key():
    output, connection = _output_with_constraints([])

    output.ensure_upsert_constraint(
        "public", "customers", ["id"], create_primary_key=True
    )

    assert _statements(connection)[1] == (
        'ALTER TABLE "public"."customers" ADD PRIMARY KEY ("id")'
    )
    output.logger.warning.assert_called_once()


def test_existing_table_without_primary_key_creates_unique_constraint():
    output, connection = _output_with_constraints([])

    output.ensure_upsert_constraint("public", "customers", ["id"])

    assert _statements(connection)[1] == (
        'ALTER TABLE "public"."customers" ADD UNIQUE ("id")'
    )
    output.logger.warning.assert_called_once()


def test_different_primary_key_creates_unique_upsert_constraint():
    output, connection = _output_with_constraints([("p", ["id"])])

    output.ensure_upsert_constraint(
        "public", "customers", ["external_id", "source"]
    )

    assert _statements(connection)[1] == (
        'ALTER TABLE "public"."customers" '
        'ADD UNIQUE ("external_id", "source")'
    )
    output.logger.warning.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("table_exists", "create_primary_key"),
    [(True, False), (False, True)],
)
async def test_table_output_only_requests_primary_key_for_new_tables(
    table_exists, create_primary_key
):
    data = pd.DataFrame({"id": [1], "name": ["Ana"]})
    output = TableOutput(
        data=data,
        tablename="customers",
        schema="public",
        if_exists="append",
        pk=["id"],
    )
    output._engine = MagicMock()
    output._engine.is_external = False
    output._engine.engine.return_value = MagicMock()
    output._engine.table_exists.return_value = table_exists

    with patch.object(pd.DataFrame, "to_sql"):
        await output.table_output(output, data)

    output._engine.ensure_upsert_constraint.assert_called_once_with(
        "public",
        "customers",
        ["id"],
        create_primary_key=create_primary_key,
    )


@pytest.mark.parametrize("use_async", [False, True])
@pytest.mark.parametrize("configured", [False, True])
def test_pg_output_role(monkeypatch, use_async, configured):
    """Use the MultiQuery write URL when configured, otherwise the existing URL."""
    credentials = db_roles.build_credentials(DBRole.MULTI_WRITE, "role_user", "p@ss/word")
    monkeypatch.setitem(db_roles._CREDENTIALS, DBRole.MULTI_WRITE, credentials if configured else None)
    engine_factory = MagicMock()
    monkeypatch.setattr(postgres, "create_engine", engine_factory)
    monkeypatch.setattr(postgres, "create_async_engine", engine_factory)
    monkeypatch.setattr(postgres, "ReflectionHelper", MagicMock())

    output = PgOutput(parent=MagicMock(jsonb_columns=None), dsn="ignored", use_async=use_async)

    expected = (
        credentials.async_sqlalchemy_url if use_async else credentials.sqlalchemy_url
    ) if configured else (postgres.async_default_dsn if use_async else postgres.sqlalchemy_url)
    assert output._dsn == expected


@pytest.mark.parametrize("flavor", ["postgresql", "postgres", "sqlalchemy"])
@pytest.mark.parametrize(
    "target",
    [
        {"tablename": "datasources"},
        {"tablename": "DataSources", "schema": None},
        {"tablename": '"datasources"', "schema": '"Public"'},
        {"tablename": "datasources", "schema": "troc", "sql_options": {"schema": "public"}},
        {"tablename": "datasources", "schema": "troc", "sql_options": {"schema": None}},
        {"tablename": "datasources", "schema": "public", "sql_options": {"schema": "troc"}},
        {"tablename": "x; DROP TABLE y"},
    ],
)
def test_rejects_protected_table(flavor, target):
    with pytest.raises(OutputError) as exc:
        TableOutput(data=pd.DataFrame({"id": [1]}), flavor=flavor, **target)
    assert exc.value.category == "data"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tablename": "datasources", "schema": "troc"},
        {"tablename": "datasources", "schema": "troc", "sql_options": {"chunksize": 10}},
        {"tablename": "datasources", "schema": "public", "flavor": "bigquery"},
        {"tablename": "datasources", "schema": "public", "flavor": "mysql"},
        {},
    ],
)
def test_allows_other_targets(kwargs):
    TableOutput(data=pd.DataFrame({"id": [1]}), **kwargs)


def test_upsert_key_quotes_are_escaped():
    """An upsert key cannot close its quoted identifier and append a statement."""
    from unittest.mock import MagicMock

    from querysource.outputs.tables.TableOutput.postgres import PgOutput

    output = PgOutput.__new__(PgOutput)
    output._engine = MagicMock()
    output.logger = MagicMock()
    conn = output._engine.begin.return_value.__enter__.return_value
    conn.execute.return_value.all.return_value = []

    output.ensure_upsert_constraint("public", "scratch", ['id"); DELETE FROM public.datasources; --'])

    sql = str(conn.execute.call_args.args[0])
    assert sql == 'ALTER TABLE "public"."scratch" ADD UNIQUE ("id""); DELETE FROM public.datasources; --")'
