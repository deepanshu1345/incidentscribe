"""fingerprint = sha256(service + alertname + normalised message)."""

from __future__ import annotations

import hashlib

from incidentscribe.grouping.normalise import normalise_message

_SEPARATOR = "\x1f"  # unit separator: cannot appear in a service or alert name


def fingerprint(service: str, alertname: str, message: str) -> str:
    """Stable 64-char hex id for one kind of alert on one service.

    The separator matters: without it ("pay" + "mentsFoo") and
    ("payments" + "Foo") would hash the same.
    """
    normalised = normalise_message(message)
    payload = _SEPARATOR.join((service.strip().lower(), alertname.strip().lower(), normalised))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
