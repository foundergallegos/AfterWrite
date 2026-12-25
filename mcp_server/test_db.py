import sys
import types

from afterwrite_mcp import db


class FakeDatabaseError(Exception):
    pass


class FakeIdentifier:
    def __init__(self, value):
        self.value = value

    def __str__(self):
        return '"' + self.value + '"'


class FakeSQL:
    def __init__(self, template):
        self.template = template

    def format(self, *parts):
        rendered = self.template
        for part in parts:
            rendered = rendered.replace("{}", str(part), 1)
        return rendered


class FakeCursor:
    def __init__(self, rows=None, error=None):
        self.rows = rows or []
        self.error = error
        self.query = None
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query, params=None):
        if self.error:
            raise self.error
        self.query = query
        self.params = params

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FakeTimestampCursor(FakeCursor):
    def __init__(self, row_timestamp, result_row=(1,)):
        super().__init__()
        self.row_timestamp = row_timestamp
        self.result_row = result_row

    def fetchall(self):
        if '"created_at" >= %s' in self.query:
            if self.row_timestamp >= self.params[-1]:
                return [self.result_row]
            return []
        return [self.result_row]


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.read_only = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return self._cursor


def install_fake_psycopg(monkeypatch, connection):
    driver = types.ModuleType("psycopg")
    driver.Error = FakeDatabaseError
    driver.connect = lambda url: connection
    sql_module = types.ModuleType("psycopg.sql")
    sql_module.SQL = FakeSQL
    sql_module.Identifier = FakeIdentifier
    driver.sql = sql_module
    monkeypatch.setitem(sys.modules, "psycopg", driver)
    monkeypatch.setitem(sys.modules, "psycopg.sql", sql_module)


def test_check_uses_read_only_connection_safe_identifiers_and_parameters(monkeypatch):
    from datetime import datetime, timezone

    cursor = FakeCursor(rows=[(1,)])
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")
    run_start = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)

    result = db.check_postcondition(
        {"type": "row_exists", "table": "customers", "field": "email", "value": "a@b"},
        run_start=run_start,
    )

    assert result["status"] == "PASS"
    assert connection.read_only is True
    assert cursor.query == (
        'SELECT 1 FROM "customers" WHERE "email" IS NOT DISTINCT FROM %s '
        'AND "created_at" >= %s LIMIT 1'
    )
    assert cursor.params == ("a@b", run_start)


def test_database_exception_returns_error_instead_of_empty_rows(monkeypatch):
    from datetime import datetime, timezone

    connection = FakeConnection(FakeCursor(error=FakeDatabaseError("connection lost")))
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {"type": "row_exists", "table": "customers", "field": "email", "value": "a@b"},
        run_start=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )

    assert result == {
        "status": "ERROR",
        "detail": "PostgreSQL check failed: connection lost",
    }


def test_field_equals_requires_a_matching_row_and_compares_its_value(monkeypatch):
    from datetime import datetime, timezone

    cursor = FakeCursor(rows=[("wrong@example.com",), ("right@example.com",)])
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {
            "type": "field_equals",
            "table": "customers",
            "field": "id",
            "value": 1,
            "expected_field": "email",
            "expected_value": "right@example.com",
        },
        run_start=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )

    assert result["status"] == "PASS"
    assert cursor.params == (1, datetime(2026, 12, 9, tzinfo=timezone.utc))
    assert '"created_at" >= %s' in cursor.query


def test_disallowed_identifier_is_rejected_before_connecting(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.delenv("DATABASE_URL", raising=False)

    result = db.check_postcondition(
        {
            "type": "row_exists",
            "table": "customers",
            "field": "email; DROP TABLE customers",
            "value": "a@b",
        },
        run_start=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )

    assert result["status"] == "ERROR"
    assert "not allowed" in result["detail"]


def test_get_run_start_uses_read_only_connection_and_returns_database_timestamp(monkeypatch):
    from datetime import datetime, timezone

    timestamp = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    cursor = FakeCursor(rows=[(timestamp,)])
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.get_run_start()

    assert result == timestamp
    assert connection.read_only is True
    assert cursor.query.template == "SELECT clock_timestamp()"


def test_get_run_start_returns_error_on_database_exception(monkeypatch):
    connection = FakeConnection(FakeCursor(error=FakeDatabaseError("connection lost")))
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.get_run_start()

    assert result == {
        "status": "ERROR",
        "detail": "PostgreSQL run-start query failed: connection lost",
    }


def test_row_exists_filters_out_rows_older_than_run_start(monkeypatch):
    from datetime import datetime, timedelta, timezone

    run_start = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    cursor = FakeTimestampCursor(row_timestamp=run_start - timedelta(seconds=1))
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {"type": "row_exists", "table": "customers", "field": "email", "value": "a@b"},
        run_start=run_start,
    )

    assert result["status"] == "FAIL"
    assert '"created_at" >= %s' in cursor.query
    assert cursor.params == ("a@b", run_start)


def test_field_equals_filters_by_run_start(monkeypatch):
    from datetime import datetime, timezone

    run_start = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    cursor = FakeCursor(rows=[("right@example.com",)])
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {
            "type": "field_equals",
            "table": "customers",
            "field": "id",
            "value": 1,
            "expected_field": "email",
            "expected_value": "right@example.com",
        },
        run_start=run_start,
    )

    assert result["status"] == "PASS"
    assert '"created_at" >= %s' in cursor.query
    assert cursor.params == (1, run_start)


def test_field_equals_does_not_match_an_old_row(monkeypatch):
    from datetime import datetime, timedelta, timezone

    run_start = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    cursor = FakeTimestampCursor(
        row_timestamp=run_start - timedelta(seconds=1),
        result_row=("right@example.com",),
    )
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {
            "type": "field_equals",
            "table": "customers",
            "field": "id",
            "value": 1,
            "expected_field": "email",
            "expected_value": "right@example.com",
        },
        run_start=run_start,
    )

    assert result["status"] == "FAIL"


def test_run_start_requires_a_configured_created_at_column(monkeypatch, tmp_path):
    from datetime import datetime, timezone

    config = tmp_path / "afterwrite.toml"
    config.write_text(
        '[tables.customers]\ncolumns = ["id", "email"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(db, "_ALLOWLIST_PATH", config)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {"type": "row_exists", "table": "customers", "field": "email", "value": "a@b"},
        run_start=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )

    assert result["status"] == "ERROR"
    assert "no created_at column configured" in result["detail"]


def test_postcondition_cannot_supply_run_start(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {
            "type": "row_exists",
            "table": "customers",
            "field": "email",
            "value": "a@b",
            "run_start": "2026-12-09",
        }
    )

    assert result["status"] == "ERROR"
    assert "supplied by the server" in result["detail"]


def test_row_exists_requires_run_start(monkeypatch):
    result = db.check_postcondition(
        {"type": "row_exists", "table": "customers", "field": "email", "value": "a@b"}
    )

    assert result == {"status": "ERROR", "detail": "run_start required"}


def test_field_equals_requires_run_start(monkeypatch):
    result = db.check_postcondition(
        {
            "type": "field_equals",
            "table": "customers",
            "field": "id",
            "value": 1,
            "expected_field": "email",
            "expected_value": "right@example.com",
        }
    )

    assert result == {"status": "ERROR", "detail": "run_start required"}


def test_row_not_exists_remains_unfiltered_without_run_start(monkeypatch):
    cursor = FakeCursor(rows=[])
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {
            "type": "row_not_exists",
            "table": "customers",
            "field": "email",
            "value": "a@b",
        }
    )

    assert result["status"] == "PASS"
    assert cursor.query == (
        'SELECT 1 FROM "customers" WHERE "email" IS NOT DISTINCT FROM %s LIMIT 1'
    )
    assert cursor.params == ("a@b",)
