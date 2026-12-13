"""Token overlap, the second signal the time window needs."""

from __future__ import annotations

import pytest

from incidentscribe.grouping.normalise import normalise_message
from incidentscribe.grouping.similarity import is_related, jaccard, tokens


def test_placeholders_and_filler_words_are_not_content():
    assert tokens("db pool exhausted: timeout after <n>ms (conn_id=<id>)") == frozenset(
        {"db", "pool", "exhausted", "timeout", "ms", "conn_id"}
    )


def test_two_unrelated_messages_share_almost_nothing():
    a = tokens(normalise_message("db pool exhausted: timeout after 5000ms"))
    b = tokens(normalise_message("payment gateway url invalid, got 404"))

    assert jaccard(a, b) < 0.2


def test_a_reworded_version_of_the_same_failure_still_scores_high():
    a = tokens(normalise_message("db pool exhausted: timeout after 5000ms"))
    b = tokens(normalise_message("db pool exhausted, timeout after 6200ms"))

    assert jaccard(a, b) >= 0.5


@pytest.mark.parametrize(("left", "right", "expected"), [(set(), set(), 1.0), ({"a"}, set(), 0.0)])
def test_empty_token_sets(left, right, expected):
    assert jaccard(frozenset(left), frozenset(right)) == expected


def test_the_same_alertname_is_related_whatever_the_message_says():
    seen = [("DBPoolExhausted", "completely different words here")]

    assert is_related("dbpoolexhausted", "nothing in common", seen, min_similarity=0.5)


def test_a_different_failure_in_the_same_service_is_not_related():
    seen = [("DBPoolExhausted", normalise_message("db pool exhausted: timeout after 5000ms"))]

    assert not is_related(
        "GatewayUnreachable",
        normalise_message("payment gateway url invalid, got 404"),
        seen,
        min_similarity=0.5,
    )


def test_an_incident_with_no_alerts_yet_is_related_to_nothing():
    assert not is_related("Anything", "anything", [], min_similarity=0.5)


def test_relatedness_matches_against_any_alert_the_incident_has_seen():
    seen = [
        ("DBPoolExhausted", normalise_message("db pool exhausted after 5000ms")),
        ("DiskFilling", normalise_message("disk usage above 90%")),
    ]

    # Matches the second one, not the first.
    assert is_related(
        "DiskCritical", normalise_message("disk usage above 95%"), seen, min_similarity=0.5
    )
