"""Synthetic unit contracts for registration intake, receipts and read-only fencing."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services.mintrud_external_registration_intake import (
    ExternalRegistrationIntakeError, prepare_registration_review,
)
from app.services.mintrud_external_registration_evidence import (
    REQUIRED_ARTIFACTS, build_external_registration_audit,
    fingerprint_evidence_manifest,
)
from app.services.mintrud_external_registration_replay import fingerprint_request
from app.services.mintrud_external_registration_receipt import (
    APPROVAL_FIELDS, PROTECTED_FIELDS, ExternalRegistrationReceiptError,
    build_receipt_payloads, snapshot_sha256,
)
from app.services import mintrud_read_workspace as workspace

NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


def uid():
    return str(uuid4())


def request_fixture():
    records = []
    for i, status in enumerate(("approved", "pending_data", "ready")):
        records.append({
            "member_id": uid(), "enrollment_id": uid(), "obligation_id": uid(),
            "external_id": str(90000000000000000000 + i),
            "expected_status": status,
            "expected_approval_event_id": uid() if status == "approved" else None,
            "expected_approval_fingerprint": "a" * 64 if status == "approved" else None,
        })
    return {
        "actor_user_id": uid(),
        "payload": {
            "operation_id": uid(), "protocol_id": uid(),
            "expected_snapshot_sha256": "b" * 64,
            "external_set_id": "90000000000000000999",
            "registered_on": "2026-11-25", "records": records,
        },
        "artifact_bytes": {name: ("synthetic:" + name).encode() for name in REQUIRED_ARTIFACTS},
    }


def test_intake_hashes_actual_bytes_and_never_authorizes():
    fixture = request_fixture()
    original = deepcopy(fixture)
    result = prepare_registration_review(**fixture)
    assert fixture == original
    assert result["mode"] == "review_only"
    assert result["artifact_count"] == len(REQUIRED_ARTIFACTS)
    assert result["evidence_manifest"]["artifacts"] == {
        name: sha256(data).hexdigest() for name, data in fixture["artifact_bytes"].items()
    }
    assert result["request"]["evidence_sha256"] == fingerprint_evidence_manifest(result["evidence_manifest"])
    assert result["request_sha256"] == fingerprint_request(result["request"])
    assert result["artifact_bytes_hashed"] is True
    for field in ("signature_verified", "artifact_contents_verified",
                  "registry_reconciliation_verified", "actor_authenticated",
                  "write_authorized", "committed"):
        assert result[field] is False
    changed = deepcopy(fixture)
    name = sorted(REQUIRED_ARTIFACTS)[0]
    changed["artifact_bytes"][name] += b"-changed"
    assert prepare_registration_review(**changed)["request_sha256"] != result["request_sha256"]


@pytest.mark.parametrize("case,code", [
    ("payload", "intake.invalid_payload_scope"),
    ("missing", "intake.invalid_artifact_scope"),
    ("type", "intake.artifact_bytes_required"),
    ("empty", "intake.invalid_artifact_size"),
    ("size", "intake.invalid_artifact_size"),
    ("total", "intake.total_size_exceeded"),
])
def test_intake_rejects_invalid_inputs(case, code, monkeypatch):
    fixture = request_fixture()
    name = sorted(REQUIRED_ARTIFACTS)[0]
    from app.services import mintrud_external_registration_intake as intake
    if case == "payload":
        fixture["payload"]["write_authorized"] = True
    elif case == "missing":
        del fixture["artifact_bytes"][name]
    elif case == "type":
        fixture["artifact_bytes"][name] = bytearray(b"synthetic")
    elif case == "empty":
        fixture["artifact_bytes"][name] = b""
    elif case == "size":
        monkeypatch.setattr(intake, "MAX_ARTIFACT_BYTES", 1)
    else:
        monkeypatch.setattr(intake, "MAX_TOTAL_BYTES", 1)
    with pytest.raises(ExternalRegistrationIntakeError, match=code.replace(".", r"\.")):
        prepare_registration_review(**fixture)


def receipt_fixture():
    prepared = prepare_registration_review(**request_fixture())
    request = prepared["request"]
    manifest = prepared["evidence_manifest"]
    before = {}
    changes = []
    for record in request["records"]:
        oid = record["obligation_id"]
        approved = record["expected_status"] == "approved"
        row = {field: None for field in PROTECTED_FIELDS}
        row.update(id=oid, registry="mintrud", enrollment_id=record["enrollment_id"],
                   status=record["expected_status"], readiness_errors=[],
                   updated_at="2026-11-24T12:00:00+00:00")
        if approved:
            row.update(approved_by_user_id=uid(), approved_at="2026-11-24T08:00:00+00:00",
                       approval_snapshot_json={"synthetic": True},
                       approval_event_id=record["expected_approval_event_id"],
                       approval_fingerprint=record["expected_approval_fingerprint"])
        before[oid] = row
        changes.append({
            "member_id": record["member_id"], "enrollment_id": record["enrollment_id"],
            "obligation_id": oid, "external_id": record["external_id"],
            "previous_status": record["expected_status"], "target_status": "accepted",
            "preserve_approval": approved, "external_set_id": request["external_set_id"],
            "registered_on": request["registered_on"], "evidence_sha256": request["evidence_sha256"],
            "create_approval": False, "create_submission_attempt": False,
            "create_submission_batch": False,
        })
    after = deepcopy(before)
    for change in changes:
        after[change["obligation_id"]].update(
            status="accepted", external_id=change["external_id"],
            accepted_at=NOW.isoformat(), updated_at=NOW.isoformat())
    audit = build_external_registration_audit(
        plan={"mode": "review_only", "write_authorized": False,
              "registration_source": "external_manual", "protocol_id": request["protocol_id"],
              "external_set_id": request["external_set_id"], "record_count": len(changes),
              "changes": changes},
        manifest=manifest, actor_user_id=request["actor_user_id"],
        operation_id=request["operation_id"], recorded_at=NOW)
    audit_rows = [{"id": uid(), **event}
                  for event in [audit["operation_event"], *audit["record_events"]]]
    return dict(request=request, manifest=manifest, recorded_at=NOW,
                before=before, after=after, audit_rows=audit_rows)


def test_receipt_exact_synthetic_delta_and_audit():
    p = receipt_fixture()
    original = deepcopy(p)
    result = build_receipt_payloads(**p)
    assert p == original
    assert result["mode"] == "rollback_only"
    assert result["operation"]["record_count"] == 3
    assert result["operation"]["request_sha256"] == fingerprint_request(p["request"])
    assert len(result["records"]) == 3
    for field in ("write_authorized", "commit_authorized", "commit_confirmed"):
        assert result[field] is False
    for record in result["records"]:
        oid = record["obligation_id"]
        assert record["before_sha256"] == snapshot_sha256(p["before"][oid])
        assert record["after_sha256"] == snapshot_sha256(p["after"][oid])
        assert record["before_sha256"] != record["after_sha256"]
        assert record["approval_preserved"] == (p["before"][oid]["status"] == "approved")
        for field in APPROVAL_FIELDS:
            assert p["before"][oid][field] == p["after"][oid][field]
    result["operation"]["request_json"]["records"].clear()
    assert p == original


@pytest.mark.parametrize("case,code", [
    ("evidence", "receipt.evidence_hash_mismatch"),
    ("scope", "receipt.obligation_scope_mismatch"),
    ("baseline", "receipt.approval_baseline_mismatch"),
    ("audit_count", "receipt.audit_count_mismatch"),
    ("audit_content", "receipt.audit_content_mismatch"),
    ("audit_duplicate", "receipt.audit_id_invalid_or_duplicate"),
])
def test_receipt_rejects_tampered_inputs(case, code):
    p = receipt_fixture()
    oid = next(k for k, row in p["before"].items() if row["status"] == "approved")
    if case == "evidence":
        p["request"]["evidence_sha256"] = "d" * 64
    elif case == "scope":
        del p["after"][oid]
    elif case == "baseline":
        p["before"][oid]["approval_fingerprint"] = "e" * 64
    elif case == "audit_count":
        p["audit_rows"].pop()
    elif case == "audit_content":
        p["audit_rows"][0]["payload"] = {}
    else:
        p["audit_rows"][1]["id"] = p["audit_rows"][0]["id"]
    with pytest.raises(ExternalRegistrationReceiptError, match=code.replace(".", r"\.")):
        build_receipt_payloads(**p)


def test_receipt_snapshot_normalizes_timezone_and_rejects_naive_time():
    row = next(iter(receipt_fixture()["before"].values()))
    row["accepted_at"] = "2026-11-25T17:00:00+05:00"
    equivalent = deepcopy(row)
    equivalent["accepted_at"] = "2026-11-25T12:00:00Z"
    assert snapshot_sha256(row) == snapshot_sha256(equivalent)
    equivalent["accepted_at"] = "2026-11-25T12:00:00"
    with pytest.raises(ExternalRegistrationReceiptError, match="receipt.invalid_timestamp"):
        snapshot_sha256(equivalent)


def fake_workspace(monkeypatch):
    # All production-looking values below are synthetic contract doubles.
    settings = SimpleNamespace(
        environment="production", mintrud_production_read_enabled=True,
        mintrud_production_read_host="synthetic.invalid",
        mintrud_production_read_role="obrportal_mintrud_reader",
    )
    monkeypatch.setattr(workspace, "settings", settings)
    url = SimpleNamespace(drivername="postgresql+asyncpg", database="obrportal",
                          host="synthetic.invalid", username=settings.mintrud_production_read_role)
    first = Mock()
    first.one.return_value = ("obrportal", url.username, url.username, "on", False)
    second = Mock()
    second.scalars.return_value.all.return_value = ["20261117_enrollment_employment"]
    session = Mock()
    session.get_bind.return_value.engine.url = url
    session.execute = AsyncMock(side_effect=[first, second])
    return settings, url, session, first, second


@pytest.mark.asyncio
async def test_read_workspace_accepts_only_verified_read_contract(monkeypatch):
    _, _, session, _, _ = fake_workspace(monkeypatch)
    await workspace.require_mintrud_read_workspace(session)
    assert session.execute.await_count == 2
    statements = [str(call.args[0]) for call in session.execute.await_args_list]
    assert all(statement.startswith("SELECT ") for statement in statements)
    assert "transaction_read_only" in statements[0]
    assert "public.alembic_version" in statements[1]
    session.commit.assert_not_called()
    session.flush.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [
    ("environment", "staging"), ("mintrud_production_read_enabled", False),
    ("mintrud_production_read_host", ""), ("mintrud_production_read_role", "owner"),
    ("database", "other"), ("drivername", "sqlite"), ("host", "other.invalid"),
    ("username", "owner"),
])
async def test_read_workspace_denies_bad_connection_contract(monkeypatch, field, value):
    settings, url, session, _, _ = fake_workspace(monkeypatch)
    setattr(settings if hasattr(settings, field) else url, field, value)
    with pytest.raises(HTTPException) as caught:
        await workspace.require_mintrud_read_workspace(session)
    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == "mintrud.read_workspace_unverified"
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["writable", "privileged", "wrong_role", "wrong_revision"])
async def test_read_workspace_denies_bad_server_evidence(monkeypatch, case):
    _, _, session, first, second = fake_workspace(monkeypatch)
    row = list(first.one.return_value)
    if case == "writable":
        row[3] = "off"
    elif case == "privileged":
        row[4] = True
    elif case == "wrong_role":
        row[2] = "owner"
    else:
        second.scalars.return_value.all.return_value = ["unexpected"]
    first.one.return_value = tuple(row)
    with pytest.raises(HTTPException) as caught:
        await workspace.require_mintrud_read_workspace(session)
    assert caught.value.status_code == 409
    assert session.execute.await_count == (2 if case == "wrong_revision" else 1)
    session.commit.assert_not_called()

@pytest.mark.asyncio
async def test_local_workspace_delegates_without_production_queries(monkeypatch):
    import sys
    from types import ModuleType
    sentinel = object()
    local = ModuleType("app.services.mintrud_local_workflow")
    local.require_local_workspace = AsyncMock(return_value=sentinel)
    monkeypatch.setitem(sys.modules, local.__name__, local)
    monkeypatch.setattr(workspace, "settings", SimpleNamespace(environment="local"))
    session = Mock()
    session.execute = AsyncMock()
    assert await workspace.require_mintrud_read_workspace(session) is sentinel
    local.require_local_workspace.assert_awaited_once_with(session)
    session.get_bind.assert_not_called()
    session.execute.assert_not_awaited()
