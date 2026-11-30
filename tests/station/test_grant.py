"""M1-2：execution_grant 签发与验签（六类失败各一条）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from smartaccess.shared.contracts import ExecutionGrant, compute_revision
from smartaccess.station.grant import VERIFY_STEPS, issue_grant, verify_grant

SECRET = "station-test-secret"
NOW = datetime(2026, 11, 30, 9, 30, tzinfo=timezone(timedelta(hours=8)))
REVISION = compute_revision({"steps": [{"id": "a"}]}, domain="workflow")


def _grant(**overrides) -> ExecutionGrant:
    payload = {
        "grant_id": "grant_20261130_0007",
        "subject": "user:zhangsan",
        "instrument_id": "氟基-2236实验室-元能极片电阻仪-01",
        "workflow_revision": REVISION,
        "parameters": {"value": {"min": 1024, "max": 65535}},
        "scope": ["execute"],
        "issued_at": "2026-11-30T09:12:00+08:00",
        "expires_at": "2026-11-30T11:12:00+08:00",
        "approver": "user:lisi",
    }
    payload.update(overrides)
    return ExecutionGrant.model_validate(payload)


def _verify(grant: ExecutionGrant, **overrides):
    kwargs = {
        "secret": SECRET,
        "now": NOW,
        "instrument_id": grant.instrument_id,
        "workflow_revision": grant.workflow_revision,
        "parameters": {"set_port": {"value": 8889}},
    }
    kwargs.update(overrides)
    return verify_grant(grant, **kwargs)


def test_issued_grant_verifies_and_signature_is_hs256_jwt() -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    assert signed.signature.startswith("HS256:")
    assert signed.signature.count(".") == 2
    decision = _verify(signed)
    assert decision.ok is True
    assert decision.step is None


def test_signature_fails_with_wrong_secret() -> None:
    signed = issue_grant(_grant(), secret="another-secret")
    decision = _verify(signed)
    assert (decision.ok, decision.step, decision.code) == (
        False,
        "signature",
        "PERMISSION_DENIED",
    )


def test_signature_fails_when_fields_change_after_signing() -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    tampered = signed.model_copy(update={"instrument_id": "别的-实验室-设备-02"})
    decision = _verify(tampered, instrument_id="别的-实验室-设备-02")
    assert decision.step == "signature"
    assert "modified" in decision.message


def test_unsigned_grant_is_rejected_before_anything_else() -> None:
    decision = _verify(_grant())
    assert decision.step == "signature"


def test_expired_grant_fails_at_validity() -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    decision = _verify(signed, now=NOW + timedelta(hours=3))
    assert decision.step == "validity"
    assert decision.message == "grant expired"


def test_not_yet_valid_grant_fails_at_validity() -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    decision = _verify(signed, now=NOW - timedelta(hours=1))
    assert decision.step == "validity"
    assert "not yet valid" in decision.message


def test_instrument_mismatch() -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    decision = _verify(signed, instrument_id="别的-实验室-设备-02")
    assert decision.step == "instrument"
    assert decision.details["instrument_id"] == "别的-实验室-设备-02"


def test_revision_mismatch() -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    other = compute_revision({"steps": [{"id": "b"}]}, domain="workflow")
    decision = _verify(signed, workflow_revision=other)
    assert decision.step == "revision"
    assert decision.details["workflow_revision"] == other


@pytest.mark.parametrize("value", [80, "80", 70000])
def test_parameter_outside_granted_range(value) -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    decision = _verify(signed, parameters={"set_port": {"value": value}})
    assert decision.step == "parameters"
    assert decision.details["step_id"] == "set_port"


def test_parameter_inside_range_passes_and_unconstrained_names_are_ignored() -> None:
    signed = issue_grant(_grant(), secret=SECRET)
    decision = _verify(signed, parameters={"set_port": {"value": "8889", "note": "x"}})
    assert decision.ok is True


def test_qualified_parameter_key_targets_one_step_only() -> None:
    signed = issue_grant(
        _grant(parameters={"set_port.value": {"min": 1024, "max": 65535}}), secret=SECRET
    )
    assert _verify(signed, parameters={"set_port": {"value": 80}}).step == "parameters"
    assert _verify(signed, parameters={"other_step": {"value": 80}}).ok is True


def test_numeric_range_does_not_constrain_non_numeric_values() -> None:
    """类型由 capability 校验；grant 只管范围。"""

    signed = issue_grant(_grant(), secret=SECRET)
    decision = _verify(signed, parameters={"payload": {"value": "not-a-number"}})
    assert decision.ok is True


def test_scope_missing() -> None:
    signed = issue_grant(_grant(scope=["prepare"]), secret=SECRET)
    decision = _verify(signed)
    assert decision.step == "scope"
    assert decision.details["required_scope"] == "execute"


def test_verification_order_is_declared() -> None:
    assert VERIFY_STEPS == (
        "signature",
        "validity",
        "instrument",
        "revision",
        "parameters",
        "scope",
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"workflow_revision": "not-a-hash"},
        {"scope": []},
        {"expires_at": "2026-11-30T08:00:00+08:00"},
        {"parameters": {"value": {"min": 10, "max": 1}}},
    ],
)
def test_malformed_grants_fail_contract_validation(overrides: dict) -> None:
    with pytest.raises(ValidationError):
        _grant(**overrides)


def test_naive_timestamps_are_interpreted_as_utc() -> None:
    grant = _grant(issued_at="2026-11-30T01:12:00", expires_at="2026-11-30T03:12:00")
    assert grant.issued_at.tzinfo is not None
    assert grant.claims()["iat"] == int(
        datetime(2026, 11, 30, 1, 12, tzinfo=timezone.utc).timestamp()
    )
