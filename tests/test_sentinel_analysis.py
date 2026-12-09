"""The Sentinel security analyzer actually analyzes.

The module once contained two copies of itself; the second, a methodless
stub, won the name binding, so SentinelSecuritySystem ran a no-op and
nothing noticed because no test imported it. These tests fail if the
stub ever comes back, and pin the detection results of the real class.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit

pytest.importorskip("numpy", reason="sentinel needs numpy")
# Deliberately not importorskip on sentinel itself: it must import even
# without scikit-learn (the optional ML dependency), so a failure here is
# a real regression, never a skip.
from jebat.features.sentinel import sentinel  # noqa: E402


def test_the_real_analyzer_is_the_one_bound() -> None:
    # The stub had zero methods of its own; the real class defines execute.
    assert "execute" in sentinel.SecurityAnalyzeSkill.__dict__
    assert hasattr(sentinel.SecurityAnalyzeSkill, "_detect_sql_injection")


def test_severity_orders_by_rank_not_alphabet() -> None:
    S = sentinel.SecuritySeverity
    assert S.INFO < S.CRITICAL < S.FATAL
    assert S.HIGH >= S.MEDIUM
    # the alphabetical trap this fixes: "info" < "critical" is False as strings
    assert not ("info" < "critical")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("payload", "expected_type"),
    [
        ({"request_params": "id=1 OR 1=1"}, "sql_injection_attempt"),
        ({"input": "<script>alert(1)</script>"}, "xss_attempt"),
        ({"request_paths": ["/api/database/dump"]}, "data_breach"),
    ],
)
async def test_threats_are_detected_with_their_type(payload, expected_type) -> None:
    skill = sentinel.SecurityAnalyzeSkill()
    result = await skill.execute(input_data={"user_id": "u1", **payload}, strict_mode=True)
    assessment = (result.data or {}).get("threat_assessment", {})
    assert assessment.get("threat_detected") is True
    assert assessment.get("threat_type") == expected_type
    assert assessment.get("severity") in {"medium", "high", "critical"}


@pytest.mark.anyio
async def test_benign_input_is_not_a_threat() -> None:
    skill = sentinel.SecurityAnalyzeSkill()
    result = await skill.execute(input_data={"user_id": "u1", "request_params": "q=hello"})
    assessment = (result.data or {}).get("threat_assessment", {})
    assert assessment.get("threat_detected") is False
