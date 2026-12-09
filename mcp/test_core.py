import pytest

from core import field_equals, row_exists, row_not_exists, validate_allowlist


def test_row_exists_reports_pass_and_fail():
    assert row_exists([{"id": 1}]) == {
        "status": "PASS",
        "detail": "Matching row exists.",
    }
    assert row_exists([])["status"] == "FAIL"


def test_row_not_exists_reports_pass_and_fail():
    assert row_not_exists([])["status"] == "PASS"
    assert row_not_exists([{"id": 1}])["status"] == "FAIL"


def test_field_equals_compares_values_without_string_coercion():
    assert field_equals(0, 0)["status"] == "PASS"
    assert field_equals(None, None)["status"] == "PASS"
    assert field_equals(0, "0")["status"] == "FAIL"


def test_validate_allowlist_accepts_only_configured_tables_and_columns():
    allowlist = {
        "tables": {
            "customers": {"columns": ["id", "email"]},
        },
    }

    assert validate_allowlist(allowlist, "customers", "email") is None

    with pytest.raises(ValueError, match="Table"):
        validate_allowlist(allowlist, "orders", "id")
    with pytest.raises(ValueError, match="Column"):
        validate_allowlist(allowlist, "customers", "password")


def test_validate_allowlist_rejects_malformed_configuration():
    with pytest.raises(ValueError, match="tables"):
        validate_allowlist({}, "customers", "email")
    with pytest.raises(ValueError, match="list of strings"):
        validate_allowlist(
            {"tables": {"customers": {"columns": "email"}}},
            "customers",
            "email",
        )