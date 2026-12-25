from datetime import datetime, timezone

from server import (
    begin_run,
    verify_field_equals,
    verify_row_exists,
    verify_row_not_exists,
)
import server


def test_row_exists_and_field_equals_require_begin_run(monkeypatch):
    monkeypatch.setattr(server, "RUN_START", None)

    error = {"status": "ERROR", "detail": "Call begin_run first"}
    assert verify_row_exists("customers", "email", "a@b") == error
    assert verify_field_equals("customers", "id", 1, "email", "a@b") == error


def test_tools_return_pass_and_fail_after_begin_run(monkeypatch):
    run_start = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(server, "RUN_START", None)
    monkeypatch.setattr(server.db, "get_run_start", lambda: run_start)

    assert begin_run()["status"] == "PASS"
    assert server.RUN_START == run_start

    results = {
        "row_exists": {"status": "PASS", "detail": "row exists"},
        "row_not_exists": {"status": "FAIL", "detail": "row exists"},
        "field_equals": {"status": "PASS", "detail": "field matches"},
    }
    calls = []

    def fake_check_postcondition(check, *, run_start):
        calls.append((check, run_start))
        return results[check["type"]]

    monkeypatch.setattr(server.db, "check_postcondition", fake_check_postcondition)

    assert verify_row_exists("customers", "email", "a@b")["status"] == "PASS"
    assert verify_row_not_exists("customers", "email", "a@b")["status"] == "FAIL"
    assert (
        verify_field_equals("customers", "id", 1, "email", "a@b")["status"]
        == "PASS"
    )
    assert all(timestamp == run_start for _, timestamp in calls)
    assert [check["type"] for check, _ in calls] == [
        "row_exists",
        "row_not_exists",
        "field_equals",
    ]


def test_begin_run_database_error_does_not_replace_run_start(monkeypatch):
    original_run_start = datetime(2026, 12, 9, 11, 0, tzinfo=timezone.utc)
    database_error = {"status": "ERROR", "detail": "database unavailable"}
    monkeypatch.setattr(server, "RUN_START", original_run_start)
    monkeypatch.setattr(server.db, "get_run_start", lambda: database_error)

    assert begin_run() == database_error
    assert server.RUN_START == original_run_start
