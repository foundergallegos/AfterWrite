"""FastMCP stdio server exposing read-only Postgres verification tools."""

from datetime import datetime
from typing import Any

from mcp.server.fastmcp import FastMCP

if __package__:
    from .afterwrite_mcp import db
else:
    from afterwrite_mcp import db


mcp = FastMCP("Synathic")
RUN_START: datetime | None = None


@mcp.tool()
def begin_run() -> dict[str, str]:
    """Call at the START of a task, before any database write.

    Records a server-generated timestamp for checking that later writes are
    fresh. The agent must not provide a timestamp.
    """
    global RUN_START

    result = db.get_run_start()
    if isinstance(result, dict):
        return result
    if not isinstance(result, datetime):
        return {"status": "ERROR", "detail": "Could not determine run start."}

    RUN_START = result
    return {"status": "PASS", "detail": "Run start recorded."}


@mcp.tool()
def verify_row_exists(table: str, field: str, value: Any) -> dict[str, str]:
    """Verify that a matching row was created during the current task.

    Call begin_run at the start of the task, before any database write, then
    call this after the write when the task requires that the row exist.
    """
    if RUN_START is None:
        return {"status": "ERROR", "detail": "Call begin_run first"}
    return db.check_postcondition(
        {"type": "row_exists", "table": table, "field": field, "value": value},
        run_start=RUN_START,
    )


@mcp.tool()
def verify_row_not_exists(table: str, field: str, value: Any) -> dict[str, str]:
    """Verify that no matching row exists.

    Call this when the task requires confirming the absence of a row. This
    check is not filtered by the task's run-start timestamp.
    """
    return db.check_postcondition(
        {"type": "row_not_exists", "table": table, "field": field, "value": value},
        run_start=RUN_START,
    )


@mcp.tool()
def verify_field_equals(
    table: str,
    field: str,
    value: Any,
    expected_field: str,
    expected_value: Any,
) -> dict[str, str]:
    """Verify a field value on a row created during the current task.

    Call begin_run at the start of the task, before any database write, then
    call this after the write when a specific field value must be confirmed.
    """
    if RUN_START is None:
        return {"status": "ERROR", "detail": "Call begin_run first"}
    return db.check_postcondition(
        {
            "type": "field_equals",
            "table": table,
            "field": field,
            "value": value,
            "expected_field": expected_field,
            "expected_value": expected_value,
        },
        run_start=RUN_START,
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")