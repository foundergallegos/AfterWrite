"""Read-only PostgreSQL checks for Synathic postconditions."""

import os
from collections.abc import Mapping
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
_ALLOWLIST_PATH = Path(__file__).resolve().parents[1] / "synathic.toml"


def _error(detail: str) -> VerificationResult:
    return {"status": "ERROR", "detail": detail}


def _load_allowlist() -> Mapping[str, object]:
    if tomllib is None:
        raise RuntimeError("TOML support requires Python 3.11+ or the tomli package.")
    with _ALLOWLIST_PATH.open("rb") as config_file:
        return tomllib.load(config_file)


def check_postcondition(check: Postcondition) -> VerificationResult:
    """Run a typed postcondition check using only DATABASE_URL."""
    if not isinstance(check, Mapping):
        return _error("Postcondition must be a mapping.")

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

    table = check["table"]
    match_field = check["field"]
    columns = [match_field]
    if check_type == "field_equals":
        columns.append(check["expected_field"])

    try:
        allowlist = _load_allowlist()
        validate_allowlist(allowlist, table, *columns)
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
            "SELECT {} FROM {} WHERE {} IS NOT DISTINCT FROM %s"
        ).format(
            sql.Identifier(check["expected_field"]),
            sql.Identifier(table),
            sql.Identifier(match_field),
        )
    else:
        query = sql.SQL(
            "SELECT 1 FROM {} WHERE {} IS NOT DISTINCT FROM %s LIMIT 1"
        ).format(sql.Identifier(table), sql.Identifier(match_field))

    try:
        with psycopg.connect(database_url) as conn:
            conn.read_only = True
            with conn.cursor() as cursor:
                cursor.execute(query, (check["value"],))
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
