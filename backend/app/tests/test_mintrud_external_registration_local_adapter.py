import unittest
from copy import deepcopy
from datetime import datetime, timezone

from app.services.mintrud_external_registration_local_adapter import (
    ExternalRegistrationAdapterError,
    validate_synthetic_numbers,
    synthetic_manifest,
    validate_frozen_participants,
    verify_database_delta,
    verify_audit_delta,
)


OPERATION = "12345678-1234-4234-8234-123456789abc"

SET_ID = "90000000000000000001"
NUMBER = "90000000000000000002"

TIME = datetime(
    2026, 11, 25, 12, 0,
    tzinfo=timezone.utc,
)


def delta_fixture():

    before = {
        "o1": {
            "status": "approved",
            "external_id": None,
            "accepted_at": None,
            "submitted_at": None,
            "approval_event_id": "unchanged",
            "approval_snapshot_json": {"frozen": True},
            "readiness_errors": [],
            "updated_at": "2026-11-24T12:00:00+00:00",
        },
    }

    after = deepcopy(before)

    after["o1"].update(
        status="accepted",
        external_id=NUMBER,
        accepted_at=TIME.isoformat(),
        updated_at=TIME.isoformat(),
    )

    return {
        "before": before,
        "after": after,
        "changes": [{
            "obligation_id": "o1",
            "external_id": NUMBER,
        }],
        "recorded_at": TIME,
    }


class LocalAdapterTests(unittest.TestCase):

    def test_synthetic_numbers(self):
        self.assertEqual(
            validate_synthetic_numbers(
                external_set_id=SET_ID,
                records=[{"external_id": NUMBER}],
            ),
            (NUMBER,),
        )

    def test_real_registration_numbers_denied(self):
        with self.assertRaises(ExternalRegistrationAdapterError):
            validate_synthetic_numbers(
                external_set_id=SET_ID,
                records=[{"external_id": "237283256"}],
            )

    def test_real_external_set_denied(self):
        with self.assertRaises(ExternalRegistrationAdapterError):
            validate_synthetic_numbers(
                external_set_id="16989636",
                records=[{"external_id": NUMBER}],
            )

    def test_duplicate_numbers_denied(self):
        with self.assertRaises(ExternalRegistrationAdapterError):
            validate_synthetic_numbers(
                external_set_id=SET_ID,
                records=[
                    {"external_id": NUMBER},
                    {"external_id": NUMBER},
                ],
            )

    def test_synthetic_manifest_deterministic(self):
        self.assertEqual(
            synthetic_manifest(OPERATION),
            synthetic_manifest(OPERATION),
        )

        self.assertEqual(
            synthetic_manifest(OPERATION)[
                "signature_verification"
            ],
            "not_performed",
        )

    def test_invalid_operation_denied(self):
        with self.assertRaises(ExternalRegistrationAdapterError):
            synthetic_manifest("invalid")

    def test_frozen_participant_integrity(self):
        row = {
            "enrollment_id": "e1",
            "obligation_id": "o1",
            "knowledge_check_result": "satisfactory",
            "knowledge_check_date": "2026-11-09",
        }

        validate_frozen_participants(
            participants=[deepcopy(row)],
            members=[deepcopy(row)],
            protocol_date="2026-11-09",
        )

        changed = {**row, "obligation_id": "o2"}

        with self.assertRaises(ExternalRegistrationAdapterError):
            validate_frozen_participants(
                participants=[changed],
                members=[row],
                protocol_date="2026-11-09",
            )

    def test_database_delta(self):
        self.assertTrue(
            verify_database_delta(**delta_fixture())
        )

    def test_approval_rewrite_denied(self):
        p = delta_fixture()

        p["after"]["o1"]["approval_snapshot_json"] = {
            "frozen": False
        }

        with self.assertRaises(ExternalRegistrationAdapterError):
            verify_database_delta(**p)

    def test_readiness_rewrite_denied(self):
        p = delta_fixture()
        p["after"]["o1"]["readiness_errors"] = ["changed"]

        with self.assertRaises(ExternalRegistrationAdapterError):
            verify_database_delta(**p)

    def test_wrong_external_id_denied(self):
        p = delta_fixture()
        p["after"]["o1"]["external_id"] = "999"

        with self.assertRaises(ExternalRegistrationAdapterError):
            verify_database_delta(**p)

    def test_wrong_accepted_timestamp_denied(self):
        p = delta_fixture()

        p["after"]["o1"]["accepted_at"] = (
            "2026-11-26T12:00:00+00:00"
        )

        with self.assertRaises(ExternalRegistrationAdapterError):
            verify_database_delta(**p)

    def test_audit_exact_match(self):
        events = [{
            "action": "synthetic",
            "entity_id": "o1",
            "payload": {"value": 1},
        }]

        self.assertTrue(
            verify_audit_delta(
                expected=events,
                actual=deepcopy(events),
            )
        )

    def test_audit_missing_or_changed_denied(self):
        expected = [{
            "action": "synthetic",
            "entity_id": "o1",
            "payload": {"value": 1},
        }]

        for actual in (
            [],
            [{
                "action": "synthetic",
                "entity_id": "o1",
                "payload": {"value": 2},
            }],
            expected + expected,
        ):
            with self.assertRaises(ExternalRegistrationAdapterError):
                verify_audit_delta(
                    expected=expected,
                    actual=actual,
                )


if __name__ == "__main__":
    unittest.main()
