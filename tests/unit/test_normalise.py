import pytest

from incidentscribe.grouping.normalise import normalise_message


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "DB pool exhausted: timeout after 5000ms (conn_id=8f2a1c)",
            "db pool exhausted: timeout after <n>ms (conn_id=<id>)",
        ),
        (
            "request 4c9f1e2a-1b3d-4f5e-8a7b-0c1d2e3f4a5b failed",
            "request <uuid> failed",
        ),
        ("upstream 10.0.3.14:8080 returned 503", "upstream <ip> returned <n>"),
        ("heap at 87% after 3 restarts", "heap at <n>% after <n> restarts"),
        ("checkpoint 0xDEADBEEF rolled back", "checkpoint <hex> rolled back"),
        ("stalled   since   2026-12-13T09:41:02.118Z", "stalled since <ts>"),
    ],
)
def test_variable_parts_are_replaced(raw: str, expected: str) -> None:
    assert normalise_message(raw) == expected


def test_near_duplicates_collapse_to_one_string() -> None:
    storm = [
        "db pool exhausted: timeout after 5000ms (conn_id=8f2a1c)",
        "db pool exhausted: timeout after 5114ms (conn_id=11bc90)",
        "DB pool exhausted: timeout after 4987ms (conn_id=aa0f3d)",
    ]
    assert len({normalise_message(line) for line in storm}) == 1


def test_different_problems_stay_different() -> None:
    a = normalise_message("db pool exhausted: timeout after 5000ms")
    b = normalise_message("upstream returned 503 after 5000ms")
    assert a != b


def test_unit_is_kept_so_ms_and_s_do_not_merge() -> None:
    assert normalise_message("took 500ms") != normalise_message("took 500s")


def test_an_all_digit_id_normalises_like_a_hex_one() -> None:
    """Regression: a storm split in two because one conn id had no letters."""
    digits = normalise_message("db pool exhausted (conn_id=000009)")
    hexish = normalise_message("db pool exhausted (conn_id=8f2a1c)")
    wordish = normalise_message("db pool exhausted (conn_id=abc-xyz)")
    assert digits == hexish == wordish == "db pool exhausted (conn_id=<id>)"


def test_only_identifier_keys_are_masked() -> None:
    # `error=timeout` carries meaning and must survive; `trace_id=` does not.
    assert normalise_message("error=timeout trace_id=99aa11") == "error=timeout trace_id=<id>"
