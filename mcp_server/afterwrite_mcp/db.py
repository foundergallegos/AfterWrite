"""Read-only PostgreSQL checks for Synathic postconditions."""

import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict

try:
    import tomllib
except ModuleNotFoundError:
    try:
        import tomli as tomllib
    except ModuleNotFoundError:
        tomllib = None

if __package__ and "." in __package__:
    from ..core import (
        VerificationResult,
        field_equals,
        row_exists,
        row_not_exists,
        validate_allowlist,
    )
else:
    from core import (
        VerificationResult,
        field_equals,
        row_exists,
        row_not_exists,
        validate_allowlist,
    )


class RowCheck(TypedDict):
    type: Literal["row_exists", "row_not_exists"]
    table: str
    field: str
    value: object


class FieldEqualsCheck(TypedDict):
    type: Literal["field_equals"]
    table: str
    field: str
    value: object
    expected_field: str
    expected_value: object


Postcondition = RowCheck | FieldEqualsCheck
_ALLOWLIST_PATH = Path(__file__).resolve().parents[1] / "afterwrite.toml"


def _error(detail: str) -> VerificationResult:
    return {"status": "ERROR", "detail": detail}


def _load_allowlist() -> Mapping[str, object]:
    if tomllib is None:
        raise RuntimeError("TOML support requires Python 3.11+ or the tomli package.")
    with _ALLOWLIST_PATH.open("rb") as config_file:
        return tomllib.load(config_file)


def get_run_start() -> datetime | VerificationResult:
    """Fetch the server-side run-start timestamp from PostgreSQL."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        return _error("DATABASE_URL is not set.")

    try:
        import psycopg
        from psycopg import sql
    except ImportError as exc:
        return _error(f"PostgreSQL driver is unavailable: {exc}")

    try:
        with psycopg.connect(database_url) as conn:
            conn.read_only = True
            with conn.cursor() as cursor:
                cursor.execute(sql.SQL("SELECT clock_timestamp()"))
                row = cursor.fetchone()
    except psycopg.Error as exc:
        return _error(f"PostgreSQL run-start query failed: {exc}")

    if not row or not isinstance(row[0], datetime):
        return _error("PostgreSQL did not return a run-start timestamp.")
    return row[0]


def _get_created_at_column(
    allowlist: Mapping[str, object],
    table: str,
) -> str | None:
    tables = allowlist.get("tables")
    if not isinstance(tables, Mapping):
        raise ValueError("Allowlist must contain a [tables] mapping.")
    table_config = tables.get(table)
    if not isinstance(table_config, Mapping):
        raise ValueError(f"Table {table!r} is not allowed.")
    created_at_column = table_config.get("created_at")
    if created_at_column is None:
        return None
    if not isinstance(created_at_column, str):
        raise ValueError(f"created_at for table {table!r} must be a column name.")
    validate_allowlist(allowlist, table, created_at_column)
    return created_at_column


def check_postcondition(
    check: Postcondition,
    *,
    run_start: datetime | None = None,
) -> VerificationResult:
    """Run a typed postcondition check using only DATABASE_URL."""
    if not isinstance(check, Mapping):
        return _error("Postcondition must be a mapping.")
    if "run_start" in check:
        return _error("run_start must be supplied by the server, not the postcondition.")
    if run_start is not None and not isinstance(run_start, datetime):
        return _error("run_start must be a datetime supplied by the server.")

    check_type = check.get("type")
    required_keys = (
        {"type", "table", "field", "value", "expected_field", "expected_value"}
        if check_type == "field_equals"
        else {"type", "table", "field", "value"}
    )
    if check_type not in ("row_exists", "row_not_exists", "field_equals"):
        return _error(f"Unsupported postcondition type: {check_type!r}.")
    if not required_keys.issubset(check):
        missing = ", ".join(sorted(required_keys.difference(check)))
        return _error(f"Missing postcondition field(s): {missing}.")
    if check_type in {"row_exists", "field_equals"} and run_start is None:
        return _error("run_start required")

    table = check["table"]
    match_field = check["field"]
    columns = [match_field]
    if check_type == "field_equals":
        columns.append(check["expected_field"])

    created_at_column = None
    try:
        allowlist = _load_allowlist()
        validate_allowlist(allowlist, table, *columns)
        if check_type in {"row_exists", "field_equals"}:
            created_at_column = _get_created_at_column(allowlist, table)
            if created_at_column is None:
                return _error(
                    f"Table {table!r} has no created_at column configured for run-start filtering."
                )
    except (OSError, ValueError, RuntimeError) as exc:
        return _error(f"Allowlist validation failed: {exc}")

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        return _error("DATABASE_URL is not set.")

    try:
        import psycopg
        from psycopg import sql
    except ImportError as exc:
        return _error(f"PostgreSQL driver is unavailable: {exc}")

    if check_type == "field_equals":
        query = sql.SQL(
            "SELECT {} FROM {} WHERE {} IS NOT DISTINCT FROM %s "
            "AND {} >= %s"
        ).format(
            sql.Identifier(check["expected_field"]),
            sql.Identifier(table),
            sql.Identifier(match_field),
            sql.Identifier(created_at_column),
        )
        params = (check["value"], run_start)
    elif check_type == "row_exists":
        query = sql.SQL(
            "SELECT 1 FROM {} WHERE {} IS NOT DISTINCT FROM %s "
            "AND {} >= %s LIMIT 1"
        ).format(
            sql.Identifier(table),
            sql.Identifier(match_field),
            sql.Identifier(created_at_column),
        )
        params = (check["value"], run_start)
    else:
        query = sql.SQL(
            "SELECT 1 FROM {} WHERE {} IS NOT DISTINCT FROM %s LIMIT 1"
        ).format(sql.Identifier(table), sql.Identifier(match_field))
        params = (check["value"],)

    try:
        with psycopg.connect(database_url) as conn:
            conn.read_only = True
            with conn.cursor() as cursor:
                cursor.execute(query, params)
                rows = cursor.fetchall()
    except psycopg.Error as exc:
        return _error(f"PostgreSQL check failed: {exc}")

    if check_type == "row_exists":
        return row_exists(rows)
    if check_type == "row_not_exists":
        return row_not_exists(rows)
    if not rows:
        return row_exists(rows)

    expected_value = check["expected_value"]
    results = [field_equals(row[0], expected_value) for row in rows]
    return next(
        (result for result in results if result["status"] == "PASS"),
        results[0],
    )
