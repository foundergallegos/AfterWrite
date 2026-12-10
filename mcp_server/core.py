"""Pure helpers for evaluating read-only database verification results."""

from collections.abc import Mapping, Sequence
from typing import Literal, TypedDict


Status = Literal["PASS", "FAIL", "ERROR"]


class VerificationResult(TypedDict):
    status: Status
    detail: str


def row_exists(rows: Sequence[object]) -> VerificationResult:
    """Pass when a database query returned at least one row."""
    if rows:
        return {"status": "PASS", "detail": "Matching row exists."}
    return {"status": "FAIL", "detail": "No matching row exists."}


def row_not_exists(rows: Sequence[object]) -> VerificationResult:
    """Pass when a database query returned no rows."""
    if not rows:
        return {"status": "PASS", "detail": "No matching row exists."}
    return {"status": "FAIL", "detail": "A matching row exists."}


def field_equals(actual: object, expected: object) -> VerificationResult:
    """Pass when a fetched field value exactly equals the expected value."""
    if actual == expected:
        return {"status": "PASS", "detail": "Field value matches expected value."}
    return {"status": "FAIL", "detail": "Field value does not match expected value."}


def validate_allowlist(
    allowlist: Mapping[str, object],
    table: str,
    *columns: str,
) -> None:
    """Raise ValueError unless the table and every column are in the TOML allowlist.

    Expected configuration shape: ``{"tables": {"customers": {"columns": [...]}}}``.
    """
    if not isinstance(allowlist, Mapping):
        raise ValueError("Allowlist must be a mapping.")
    if not isinstance(table, str) or not table:
        raise ValueError("Table name must be a non-empty string.")
    if any(not isinstance(column, str) or not column for column in columns):
        raise ValueError("Column names must be non-empty strings.")

    tables = allowlist.get("tables")
    if not isinstance(tables, Mapping):
        raise ValueError("Allowlist must contain a [tables] mapping.")

    table_config = tables.get(table)
    if not isinstance(table_config, Mapping):
        raise ValueError(f"Table {table!r} is not allowed.")

    allowed_columns = table_config.get("columns")
    if (
        not isinstance(allowed_columns, Sequence)
        or isinstance(allowed_columns, (str, bytes))
        or any(not isinstance(column, str) for column in allowed_columns)
    ):
        raise ValueError(f"Allowlist columns for table {table!r} must be a list of strings.")

    for column in columns:
        if column not in allowed_columns:
            raise ValueError(f"Column {column!r} is not allowed for table {table!r}.")