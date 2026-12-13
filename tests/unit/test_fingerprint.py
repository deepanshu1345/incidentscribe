from incidentscribe.grouping.fingerprint import fingerprint


def test_is_stable_across_calls() -> None:
    args = ("payments", "DBPoolExhausted", "timeout after 5000ms")
    assert fingerprint(*args) == fingerprint(*args)


def test_is_64_hex_chars() -> None:
    fp = fingerprint("payments", "DBPoolExhausted", "boom")
    assert len(fp) == 64
    assert set(fp) <= set("0123456789abcdef")


def test_near_duplicate_messages_share_a_fingerprint() -> None:
    a = fingerprint("payments", "DBPoolExhausted", "timeout after 5000ms (id=8f2a1c)")
    b = fingerprint("payments", "DBPoolExhausted", "timeout after 5231ms (id=0ab993)")
    assert a == b


def test_service_is_part_of_the_identity() -> None:
    assert fingerprint("payments", "HighLatency", "slow") != fingerprint(
        "search", "HighLatency", "slow"
    )


def test_field_boundaries_cannot_be_smeared() -> None:
    # Without a separator these two would concatenate to the same payload.
    assert fingerprint("pay", "mentsBoom", "x") != fingerprint("payments", "Boom", "x")


def test_case_and_padding_do_not_matter() -> None:
    assert fingerprint("Payments", " DBPoolExhausted ", "Timeout") == fingerprint(
        "payments", "dbpoolexhausted", "timeout"
    )
