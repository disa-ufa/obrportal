import hashlib
import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID

from app.services.mintrud_external_registration_policy import (
    plan_external_registration,
)

from app.services.mintrud_external_registration_evidence import (
    REQUIRED_ARTIFACTS,
    ExternalRegistrationEvidenceError,
    build_evidence_manifest,
    fingerprint_evidence_manifest,
    build_external_registration_audit,
)


def uid(n):
    return str(UUID(int=n))


def fixture():
    manifest = build_evidence_manifest({
        key: hashlib.sha256(key.encode()).hexdigest()
        for key in REQUIRED_ARTIFACTS
    })

    records = []
    rows = []

    statuses = (
        ["approved"] * 17
        + ["pending_data"] * 55
        + ["ready"] * 3
    )

    for i, status in enumerate(statuses, 1):

        approved = status == "approved"

        event_id = uid(4000 + i) if approved else None
        fingerprint = "a" * 64 if approved else None

        identity = {
            "member_id": uid(1000 + i),
            "enrollment_id": uid(2000 + i),
            "obligation_id": uid(3000 + i),
        }

        records.append({
            **identity,
            "external_id": str(100000000 + i),
            "expected_status": status,
            "expected_approval_event_id": event_id,
            "expected_approval_fingerprint": fingerprint,
        })

        rows.append({
            **identity,
            "protocol_id": uid(1),
            "registry": "mintrud",
            "status": status,
            "enrollment_status": "completed",
            "knowledge_check_result": "satisfactory",
            "external_id": None,
            "submitted_at": None,
            "accepted_at": None,
            "approval_invalidated_at": None,
            "approval_event_id": event_id,
            "approval_fingerprint": fingerprint,
            "approved_at": "2026-11-24T08:00:00Z" if approved else None,
            "submission_attempt_count": 0,
            "batch_item_count": 0,
        })

    plan = plan_external_registration(
        protocol_id=uid(1),
        external_set_id="12345678",
        registered_on="2026-11-25",
        evidence_sha256=fingerprint_evidence_manifest(manifest),
        records=records,
        current_rows=rows,
        existing_external_ids=[],
    )

    return {
        "plan": plan,
        "manifest": manifest,
        "actor_user_id": uid(2),
        "operation_id": "12345678-1234-4234-8234-123456789abc",
        "recorded_at": datetime(
            2026, 11, 25, 12, 0, tzinfo=timezone.utc
        ),
    }


class ExternalRegistrationEvidenceTests(unittest.TestCase):

    def denied(self, payload, code):
        before = deepcopy(payload)

        with self.assertRaisesRegex(
            ExternalRegistrationEvidenceError,
            code.replace(".", r"\."),
        ):
            build_external_registration_audit(**payload)

        self.assertEqual(payload, before)

    def test_75_records_and_operation_event(self):
        p = fixture()
        before = deepcopy(p)

        result = build_external_registration_audit(**p)

        self.assertEqual(result["event_count"], 76)
        self.assertEqual(len(result["record_events"]), 75)
        self.assertFalse(result["write_authorized"])

        self.assertEqual(
            len({
                row["entity_id"]
                for row in result["record_events"]
            }),
            75,
        )

        self.assertEqual(
            sum(
                row["payload"]["approval_preserved"]
                for row in result["record_events"]
            ),
            17,
        )

        self.assertEqual(p, before)

    def test_deterministic_manifest_hash(self):
        p = fixture()
        artifacts = p["manifest"]["artifacts"]

        reversed_manifest = build_evidence_manifest(
            dict(reversed(list(artifacts.items())))
        )

        self.assertEqual(
            fingerprint_evidence_manifest(p["manifest"]),
            fingerprint_evidence_manifest(reversed_manifest),
        )

    def test_missing_signature_artifact(self):
        p = fixture()
        p["manifest"]["artifacts"].pop(
            "registry_extract_signature"
        )
        self.denied(p, "evidence.artifact_scope_mismatch")

    def test_invalid_digest(self):
        p = fixture()
        p["manifest"]["artifacts"]["registry_extract_pdf"] = "bad"
        self.denied(p, "evidence.invalid_artifact_hash")

    def test_signature_not_falsely_verified(self):
        p = fixture()
        p["manifest"]["signature_verification"] = "verified"
        self.denied(p, "evidence.manifest_changed")

    def test_evidence_hash_changed(self):
        p = fixture()
        p["manifest"]["artifacts"]["registry_extract_pdf"] = "f" * 64
        self.denied(p, "evidence.record_scope_mismatch")

    def test_invalid_actor(self):
        p = fixture()
        p["actor_user_id"] = "unknown"
        self.denied(p, "evidence.invalid_actor")

    def test_invalid_operation_id(self):
        p = fixture()
        p["operation_id"] = uid(10)
        self.denied(p, "evidence.invalid_operation_id")

    def test_naive_timestamp(self):
        p = fixture()
        p["recorded_at"] = datetime(2026, 11, 25)
        self.denied(p, "evidence.invalid_recorded_at")

    def test_fabricated_approval(self):
        p = fixture()
        p["plan"]["changes"][20]["create_approval"] = True
        self.denied(p, "evidence.fabricated_history")

    def test_duplicate_external_id(self):
        p = fixture()
        rows = p["plan"]["changes"]
        rows[1]["external_id"] = rows[0]["external_id"]
        self.denied(p, "evidence.duplicate_external_id")

    def test_changed_external_set(self):
        p = fixture()
        p["plan"]["changes"][0]["external_set_id"] = "999999"
        self.denied(p, "evidence.record_scope_mismatch")

    def test_mixed_dates(self):
        p = fixture()
        p["plan"]["changes"][0]["registered_on"] = "2026-11-26"
        self.denied(p, "evidence.mixed_registration_dates")

    def test_date_and_recording_time_are_separate(self):
        p = fixture()
        p["recorded_at"] = datetime(
            2026, 11, 27, 8, 0, tzinfo=timezone.utc
        )

        result = build_external_registration_audit(**p)

        row = result["record_events"][0]["payload"]

        self.assertEqual(row["registered_on"], "2026-11-25")
        self.assertEqual(
            row["recorded_at"],
            "2026-11-27T08:00:00+00:00",
        )

    def test_no_personal_identity_fields(self):
        result = build_external_registration_audit(**fixture())

        payload = json.dumps(
            result, ensure_ascii=False
        ).lower()

        for forbidden in (
            "snils",
            "passport",
            "first_name",
            "last_name",
            "patronymic",
            "password",
        ):
            self.assertNotIn(forbidden, payload)

    def test_no_write_authority(self):
        p = fixture()
        p["plan"]["write_authorized"] = True
        self.denied(p, "evidence.invalid_plan")


if __name__ == "__main__":
    unittest.main()
