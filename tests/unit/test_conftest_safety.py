"""The fixture must never be able to point at the application database."""

from __future__ import annotations

import pytest

from tests.conftest import database_url_for_tests


def test_the_test_database_is_not_the_application_database(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)

    url = database_url_for_tests()

    assert url.endswith("/incidentscribe_test")
    assert not url.endswith("/incidentscribe")


def test_an_explicit_override_wins(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://u:p@host:5432/somewhere")

    assert database_url_for_tests() == "postgresql+asyncpg://u:p@host:5432/somewhere"


@pytest.mark.parametrize(
    ("database_url", "expected"),
    [
        ("postgresql+asyncpg://u:p@h:5432/incidentscribe", "/incidentscribe_test"),
        ("postgresql+asyncpg://u:p@h:5432/incidentscribe_test", "/incidentscribe_test"),
        ("postgresql+asyncpg://u:p@h:5432/prod_db", "/prod_db_test"),
    ],
)
def test_the_suffix_is_added_once(monkeypatch, database_url, expected):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.setattr("tests.conftest.settings.database_url", database_url)

    assert database_url_for_tests().endswith(expected)
