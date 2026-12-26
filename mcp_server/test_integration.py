import os
import uuid

import psycopg
import pytest

import server
from server import begin_run, verify_row_exists, verify_row_not_exists


@pytest.fixture(scope="session")
def postgres_urls():
    verifier_url = os.environ.get("DATABASE_URL")
    writer_url = os.environ.get("AFTERWRITE_TEST_WRITER_URL")
    if not verifier_url or not writer_url:
        pytest.skip(
            "Set DATABASE_URL and AFTERWRITE_TEST_WRITER_URL to run PostgreSQL integration tests."
        )

    for role, url in (("verifier", verifier_url), ("writer", writer_url)):
        try:
            with psycopg.connect(url, connect_timeout=3) as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1")
        except psycopg.Error as exc:
            pytest.skip(f"The {role} PostgreSQL connection is unreachable: {exc}")

    return {"verifier": verifier_url, "writer": writer_url}


@pytest.fixture(autouse=True)
def reset_run_start(monkeypatch):
    monkeypatch.setattr(server, "RUN_START", None)


@pytest.fixture
def customer_email(postgres_urls):
    email = f"integration-{uuid.uuid4().hex}@example.com"
    yield email

    with psycopg.connect(postgres_urls["writer"], connect_timeout=3) as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM customers WHERE email = %s", (email,))


def test_row_exists_returns_error_without_begin_run(customer_email):
    assert verify_row_exists("customers", "email", customer_email) == {
        "status": "ERROR",
        "detail": "Call begin_run first",
    }


def test_row_inserted_after_begin_run_passes(postgres_urls, customer_email):
    assert begin_run()["status"] == "PASS"

    with psycopg.connect(postgres_urls["writer"], connect_timeout=3) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO customers (name, email) VALUES (%s, %s)",
                ("Integration Customer", customer_email),
            )

    assert verify_row_exists("customers", "email", customer_email)["status"] == "PASS"


def test_row_created_before_begin_run_fails(postgres_urls, customer_email):
    with psycopg.connect(postgres_urls["writer"], connect_timeout=3) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO customers (name, email, created_at) "
                "VALUES (%s, %s, now() - interval '1 day')",
                ("Old Integration Customer", customer_email),
            )

    assert begin_run()["status"] == "PASS"
    assert verify_row_exists("customers", "email", customer_email)["status"] == "FAIL"


def test_missing_email_passes_row_not_exists(customer_email):
    assert verify_row_not_exists("customers", "email", customer_email)["status"] == "PASS"


def test_table_not_in_allowlist_returns_error(customer_email):
    result = verify_row_not_exists("not_allowed", "email", customer_email)

    assert result["status"] == "ERROR"
