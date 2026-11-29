import unittest
from copy import deepcopy
from uuid import UUID

from app.services.mintrud_external_registration_policy import (
    ExternalRegistrationPolicyError,
    plan_external_registration,
)


def uid(n):
    return str(UUID(int=n))


def fixture():
    records = []
    rows = []

    statuses = (
        ["approved"] * 17
        + ["pending_data"] * 55
        + ["ready"] * 3
    )

    for i, status in enumerate(statuses, 1):
        approved = status == "approved"

        record = {
            "member_id": uid(1000 + i),
            "enrollment_id": uid(2000 + i),
            "obligation_id": uid(3000 + i),
            "external_id": str(100000000 + i),
            "expected_status": status,
            "expected_approval_event_id":
                uid(4000 + i) if approved else None,
            "expected_approval_fingerprint":
                "a" * 64 if approved else None,
        }

        row = {
            "member_id": record["member_id"],
            "enrollment_id": record["enrollment_id"],
            "obligation_id": record["obligation_id"],
            "protocol_id": uid(1),
            "registry": "mintrud",
            "status": status,
            "enrollment_status": "completed",
            "knowledge_check_result": "satisfactory",
            "external_id": None,
            "submitted_at": None,
            "accepted_at": None,
            "approval_invalidated_at": None,
            "approval_event_id":
                record["expected_approval_event_id"],
            "approval_fingerprint":
                record["expected_approval_fingerprint"],
            "approved_at":
                "2026-11-24T05:00:00Z" if approved else None,
            "submission_attempt_count": 0,
            "batch_item_count": 0,
        }

        records.append(record)
        rows.append(row)

    return {
        "protocol_id": uid(1),
        "external_set_id": "12345678",
        "registered_on": "2026-11-25",
        "evidence_sha256": "b" * 64,
        "records": records,
        "current_rows": rows,
        "existing_external_ids": [],
    }


class ExternalRegistrationPolicyTests(unittest.TestCase):

    def denied(self, payload, code):
        before = deepcopy(payload)

        with self.assertRaisesRegex(
            ExternalRegistrationPolicyError,
            code.replace(".", r"\."),
        ):
            plan_external_registration(**payload)

        self.assertEqual(payload, before)

    def test_full_75_record_plan(self):
        payload = fixture()
        before = deepcopy(payload)
        plan = plan_external_registration(**payload)

        self.assertEqual(plan["record_count"], 75)
        self.assertEqual(plan["mode"], "review_only")
        self.assertFalse(plan["write_authorized"])

        self.assertEqual(
            sum(r["preserve_approval"] for r in plan["changes"]),
            17,
        )

        for row in plan["changes"]:
            self.assertEqual(row["target_status"], "accepted")
            self.assertFalse(row["create_approval"])
            self.assertFalse(row["create_submission_attempt"])
            self.assertFalse(row["create_submission_batch"])

        self.assertEqual(payload, before)

    def test_duplicate_registration_number(self):
        p = fixture()
        p["records"][1]["external_id"] = p["records"][0]["external_id"]
        self.denied(p, "external.duplicate_registration_number")

    def test_external_number_collision(self):
        p = fixture()
        p["existing_external_ids"] = [p["records"][0]["external_id"]]
        self.denied(p, "external.registration_number_collision")

    def test_missing_current_row(self):
        p = fixture()
        p["current_rows"].pop()
        self.denied(p, "external.scope_count_mismatch")

    def test_changed_status(self):
        p = fixture()
        p["current_rows"][0]["status"] = "ready"
        self.denied(p, "external.status_mismatch")

    def test_already_accepted(self):
        p = fixture()
        p["current_rows"][0]["status"] = "accepted"
        self.denied(p, "external.status_mismatch")

    def test_existing_registration(self):
        p = fixture()
        p["current_rows"][0]["external_id"] = "999999999"
        self.denied(p, "external.protected_history")

    def test_changed_approval(self):
        p = fixture()
        p["current_rows"][0]["approval_fingerprint"] = "c" * 64
        self.denied(p, "external.approval_baseline_changed")

    def test_existing_batch(self):
        p = fixture()
        p["current_rows"][0]["batch_item_count"] = 1
        self.denied(p, "external.existing_submission_history")

    def test_existing_attempt(self):
        p = fixture()
        p["current_rows"][0]["submission_attempt_count"] = 1
        self.denied(p, "external.existing_submission_history")

    def test_wrong_registry(self):
        p = fixture()
        p["current_rows"][0]["registry"] = "frdo"
        self.denied(p, "external.identity_mismatch")

    def test_wrong_protocol(self):
        p = fixture()
        p["current_rows"][0]["protocol_id"] = uid(999)
        self.denied(p, "external.identity_mismatch")

    def test_unfinished_training(self):
        p = fixture()
        p["current_rows"][0]["enrollment_status"] = "active"
        self.denied(p, "external.training_not_confirmed")

    def test_invalid_evidence_hash(self):
        p = fixture()
        p["evidence_sha256"] = "invalid"
        self.denied(p, "external.invalid_evidence_hash")

    def test_duplicate_obligation(self):
        p = fixture()
        p["records"][1]["obligation_id"] = (
            p["records"][0]["obligation_id"]
        )
        self.denied(p, "external.duplicate_obligation_id")

    def test_invalidated_approval(self):
        p = fixture()
        p["current_rows"][0]["approval_invalidated_at"] = (
            "2026-11-25T10:00:00Z"
        )
        self.denied(p, "external.protected_history")


if __name__ == "__main__":
    unittest.main()
