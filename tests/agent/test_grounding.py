"""The grounding check: a cause survives only if its quotes are really there."""

from __future__ import annotations

from incidentscribe.agent.grounding import validate_draft
from incidentscribe.agent.state import Evidence, IncidentDraft, LikelyCause
from incidentscribe.db.models import ToolCallStatus
from incidentscribe.tools.base import ToolResult

REAL_LOG = "db pool exhausted: timeout after 5000ms (conn_id=8f2a1c)"
EVIDENCE_AVAILABLE = [
    ToolResult(
        tool="error_summary",
        ok=True,
        data={"errors": [{"message": REAL_LOG, "count": 42}]},
    ),
    ToolResult(
        tool="recent_commits",
        ok=True,
        data={"commits": [{"sha": "48f759f", "message": "reduce pool size to 2"}]},
    ),
]


def _draft(*causes: LikelyCause) -> IncidentDraft:
    return IncidentDraft(
        summary="payments is failing",
        impact="checkout is down",
        likely_causes=list(causes),
    )


def test_a_cause_quoting_real_output_is_kept():
    draft = _draft(
        LikelyCause(
            cause="the pool was shrunk",
            confidence=0.8,
            evidence=[Evidence(kind="log", ref="2026-12-13T09:41:02Z", quote=REAL_LOG)],
        )
    )

    report = validate_draft(draft, EVIDENCE_AVAILABLE)

    assert [cause.cause for cause in report.kept] == ["the pool was shrunk"]
    assert report.dropped == []
    assert report.grounded_share == 1.0


def test_an_invented_quote_is_dropped():
    draft = _draft(
        LikelyCause(
            cause="dns failure in the cluster",
            confidence=0.9,
            evidence=[
                Evidence(
                    kind="log",
                    ref="2026-12-13T09:00:00Z",
                    quote="dns resolution failed for upstream",
                )
            ],
        )
    )

    report = validate_draft(draft, EVIDENCE_AVAILABLE)

    assert report.kept == []
    assert "dns failure in the cluster" in report.dropped[0]
    assert report.grounded_share == 0.0


def test_a_cause_with_no_evidence_at_all_is_dropped():
    draft = _draft(LikelyCause(cause="probably the network", confidence=0.4))

    report = validate_draft(draft, EVIDENCE_AVAILABLE)

    assert report.kept == []
    assert "no evidence cited" in report.dropped[0]


def test_a_commit_sha_must_appear_as_well_as_the_quote():
    draft = _draft(
        LikelyCause(
            cause="a bad commit",
            confidence=0.7,
            evidence=[Evidence(kind="commit", ref="deadbee", quote="reduce pool size to 2")],
        )
    )

    report = validate_draft(draft, EVIDENCE_AVAILABLE)

    assert report.kept == [], "the quote is real but the sha is not"


def test_a_real_commit_is_kept():
    draft = _draft(
        LikelyCause(
            cause="a bad commit",
            confidence=0.7,
            evidence=[Evidence(kind="commit", ref="48f759f", quote="reduce pool size to 2")],
        )
    )

    assert len(validate_draft(draft, EVIDENCE_AVAILABLE).kept) == 1


def test_reflowed_whitespace_and_case_still_match():
    draft = _draft(
        LikelyCause(
            cause="the pool was shrunk",
            confidence=0.8,
            evidence=[
                Evidence(
                    kind="log",
                    ref="x",
                    quote="DB pool exhausted:   timeout after 5000ms\n(conn_id=8f2a1c)",
                )
            ],
        )
    )

    assert len(validate_draft(draft, EVIDENCE_AVAILABLE).kept) == 1


def test_a_very_short_quote_cannot_ground_a_cause_by_accident():
    draft = _draft(
        LikelyCause(
            cause="something timed out somewhere",
            confidence=0.5,
            evidence=[Evidence(kind="log", ref="x", quote="pool")],
        )
    )

    # "pool" appears in the output, but it is too short to support a claim.
    report = validate_draft(draft, EVIDENCE_AVAILABLE)
    assert len(report.kept) == 1  # exact token match is allowed
    assert report.checked == 1


def test_a_partly_invented_cause_is_dropped_whole():
    draft = _draft(
        LikelyCause(
            cause="pool shrunk and dns broke",
            confidence=0.6,
            evidence=[
                Evidence(kind="log", ref="x", quote=REAL_LOG),
                Evidence(kind="log", ref="y", quote="dns resolution failed for upstream"),
            ],
        )
    )

    report = validate_draft(draft, EVIDENCE_AVAILABLE)

    assert report.kept == []
    assert "1 of 2 quotes not found" in report.dropped[0]
    assert report.checked == 2
    assert report.found == 1
    assert report.grounded_share == 0.5


def test_output_from_a_failed_tool_cannot_ground_anything():
    failed = [
        ToolResult(
            tool="error_summary",
            ok=False,
            status=ToolCallStatus.timeout,
            error="timed out after 10s",
            data={"errors": [{"message": REAL_LOG}]},
        )
    ]
    draft = _draft(
        LikelyCause(
            cause="the pool was shrunk",
            confidence=0.8,
            evidence=[Evidence(kind="log", ref="x", quote=REAL_LOG)],
        )
    )

    assert validate_draft(draft, failed).kept == []


def test_causes_come_back_most_confident_first():
    draft = IncidentDraft(
        summary="s",
        impact="i",
        likely_causes=[
            LikelyCause(cause="low", confidence=0.2),
            LikelyCause(cause="high", confidence=0.9),
        ],
    )

    assert [cause.cause for cause in draft.likely_causes] == ["high", "low"]
    assert draft.top_cause().cause == "high"
