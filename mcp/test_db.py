import sys
import types

from synathic_mcp import db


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

    def execute(self, query, params):
        if self.error:
            raise self.error
        self.query = query
        self.params = params

    def fetchall(self):
        return self.rows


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
    cursor = FakeCursor(rows=[(1,)])
    connection = FakeConnection(cursor)
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {"type": "row_exists", "table": "customers", "field": "email", "value": "a@b"}
    )

    assert result["status"] == "PASS"
    assert connection.read_only is True
    assert cursor.query == 'SELECT 1 FROM "customers" WHERE "email" IS NOT DISTINCT FROM %s LIMIT 1'
    assert cursor.params == ("a@b",)


def test_database_exception_returns_error_instead_of_empty_rows(monkeypatch):
    connection = FakeConnection(FakeCursor(error=FakeDatabaseError("connection lost")))
    install_fake_psycopg(monkeypatch, connection)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/db")

    result = db.check_postcondition(
        {"type": "row_exists", "table": "customers", "field": "email", "value": "a@b"}
    )

    assert result == {
        "status": "ERROR",
        "detail": "PostgreSQL check failed: connection lost",
    }


def test_field_equals_requires_a_matching_row_and_compares_its_value(monkeypatch):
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
        }
    )

    assert result["status"] == "PASS"
    assert cursor.params == (1,)


def test_disallowed_identifier_is_rejected_before_connecting(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    result = db.check_postcondition(
        {
            "type": "row_exists",
            "table": "customers",
            "field": "email; DROP TABLE customers",
            "value": "a@b",
        }
    )

    assert result["status"] == "ERROR"
    assert "not allowed" in result["detail"]
