import unittest

from copy import deepcopy
from uuid import uuid4

from app.services.mintrud_external_registration_replay import (
    ExternalRegistrationReplayError,
    normalize_request,
    fingerprint_request,
    build_receipt_identity,
    classify_request,
)


def uid():
    return str(uuid4())


def make_request(count=75):
    records = []

    for index in range(count):

        status = (
            "approved" if index < 17
            else "pending_data" if index < 72
            else "ready"
        )

        records.append({
            "member_id": uid(),
            "enrollment_id": uid(),
            "obligation_id": uid(),
            "external_id": str(90000000000000000000 + index),
            "expected_status": status,
            "expected_approval_event_id": (
                uid() if status == "approved" else None
            ),
            "expected_approval_fingerprint": (
                "a" * 64 if status == "approved" else None
            ),
        })

    return {
        "operation_id": uid(),
        "actor_user_id": uid(),
        "protocol_id": uid(),
        "expected_snapshot_sha256": "b" * 64,
        "external_set_id": "90000000000000000999",
        "registered_on": "2026-11-25",
        "evidence_sha256": "c" * 64,
        "records": records,
    }


class ReplayContractTests(unittest.TestCase):

    def setUp(self):
        self.request = make_request()
        self.receipt = build_receipt_identity(self.request)

    def classify(self, request=None, receipt=None):
        return classify_request(
            request=self.request if request is None else request,
            stored_receipt=receipt,
        )

    def test_new_request_is_not_write_authority(self):

        result = self.classify()

        self.assertEqual(
            result["classification"], "new_candidate"
        )

        self.assertIs(result["write_authorized"], False)
        self.assertIs(result["commit_confirmed"], False)

    def test_exact_replay_is_only_candidate(self):

        result = self.classify(receipt=self.receipt)

        self.assertEqual(
            result["classification"], "replay_candidate"
        )

        self.assertIs(result["write_authorized"], False)
        self.assertIs(result["commit_confirmed"], False)

    def test_reordered_records_have_same_identity(self):

        changed = deepcopy(self.request)
        changed["records"].reverse()

        self.assertEqual(
            fingerprint_request(changed),
            fingerprint_request(self.request),
        )

        result = self.classify(changed, self.receipt)

        self.assertEqual(
            result["classification"], "replay_candidate"
        )

    def test_input_not_mutated_or_shared(self):

        original = deepcopy(self.request)
        receipt = build_receipt_identity(self.request)

        self.assertEqual(self.request, original)

        receipt["request"]["records"][0]["external_id"] = "42"

        self.assertEqual(self.request, original)

    def test_changed_registration_number_conflicts(self):

        changed = deepcopy(self.request)
        changed["records"][0]["external_id"] = "42"

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.request_conflict",
        ):
            self.classify(changed, self.receipt)

    def test_changed_scope_conflicts(self):

        changed = deepcopy(self.request)
        changed["records"].pop()

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.request_conflict",
        ):
            self.classify(changed, self.receipt)

    def test_changed_approval_conflicts(self):

        for key, value in (
            ("expected_approval_event_id", uid()),
            ("expected_approval_fingerprint", "d" * 64),
        ):

            with self.subTest(key=key):

                changed = deepcopy(self.request)
                changed["records"][0][key] = value

                with self.assertRaisesRegex(
                    ExternalRegistrationReplayError,
                    "replay.request_conflict",
                ):
                    self.classify(changed, self.receipt)

    def test_changed_header_fields_conflict(self):

        changes = {
            "actor_user_id": uid(),
            "protocol_id": uid(),
            "expected_snapshot_sha256": "d" * 64,
            "external_set_id": "42",
            "registered_on": "2026-11-26",
            "evidence_sha256": "e" * 64,
        }

        for key, value in changes.items():

            with self.subTest(key=key):

                changed = deepcopy(self.request)
                changed[key] = value

                with self.assertRaisesRegex(
                    ExternalRegistrationReplayError,
                    "replay.request_conflict",
                ):
                    self.classify(changed, self.receipt)

    def test_different_operation_id_rejected(self):

        changed = deepcopy(self.request)
        changed["operation_id"] = uid()

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.operation_identity_mismatch",
        ):
            self.classify(changed, self.receipt)

    def test_corrupt_receipt_hash_rejected(self):

        broken = deepcopy(self.receipt)
        broken["request_sha256"] = "0" * 64

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.stored_receipt_integrity_failed",
        ):
            self.classify(receipt=broken)

    def test_corrupt_receipt_content_rejected(self):

        broken = deepcopy(self.receipt)
        broken["request"]["records"][0]["external_id"] = "42"

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.stored_receipt_integrity_failed",
        ):
            self.classify(receipt=broken)

    def test_duplicate_identities_rejected(self):

        for field in (
            "member_id",
            "enrollment_id",
            "obligation_id",
            "external_id",
        ):

            with self.subTest(field=field):

                changed = deepcopy(self.request)

                changed["records"][1][field] = (
                    changed["records"][0][field]
                )

                with self.assertRaisesRegex(
                    ExternalRegistrationReplayError,
                    "replay.duplicate_" + field,
                ):
                    normalize_request(changed)

    def test_invalid_approval_baselines_rejected(self):

        changed = deepcopy(self.request)
        changed["records"][0]["expected_approval_event_id"] = None

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.invalid_approval_baseline",
        ):
            normalize_request(changed)

        changed = deepcopy(self.request)
        changed["records"][20]["expected_approval_event_id"] = uid()

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.unexpected_approval_baseline",
        ):
            normalize_request(changed)

    def test_invalid_scalar_values_rejected(self):

        changes = {
            "operation_id": "00000000-0000-0000-0000-000000000000",
            "actor_user_id": None,
            "protocol_id": [],
            "registered_on": "2026-02-30",
            "evidence_sha256": "bad",
            "external_set_id": "00042",
        }

        for field, value in changes.items():

            with self.subTest(field=field):

                changed = deepcopy(self.request)
                changed[field] = value

                with self.assertRaises(
                    ExternalRegistrationReplayError
                ):
                    normalize_request(changed)

        for value in ("0", "-42", " 42", 42, True, None):

            changed = deepcopy(self.request)
            changed["records"][0]["external_id"] = value

            with self.assertRaises(
                ExternalRegistrationReplayError
            ):
                normalize_request(changed)

    def test_invalid_fields_and_scope_rejected(self):

        for records in (
            [],
            make_request(101)["records"],
        ):

            changed = deepcopy(self.request)
            changed["records"] = records

            with self.assertRaisesRegex(
                ExternalRegistrationReplayError,
                "replay.invalid_record_count",
            ):
                normalize_request(changed)

        changed = deepcopy(self.request)
        changed["commit_authorized"] = True

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.invalid_request_fields",
        ):
            normalize_request(changed)

        changed = deepcopy(self.request)
        changed["records"][0]["unexpected"] = True

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.invalid_record_fields",
        ):
            normalize_request(changed)

        changed = deepcopy(self.request)
        changed["records"][0]["expected_status"] = "accepted"

        with self.assertRaisesRegex(
            ExternalRegistrationReplayError,
            "replay.invalid_source_status",
        ):
            normalize_request(changed)

    def test_full_75_record_scope_preserved(self):

        canonical = normalize_request(self.request)

        self.assertEqual(len(canonical["records"]), 75)

        self.assertEqual(
            sum(
                row["expected_status"] == "approved"
                for row in canonical["records"]
            ),
            17,
        )

        self.assertEqual(
            sum(
                row["expected_status"] == "pending_data"
                for row in canonical["records"]
            ),
            55,
        )

        self.assertEqual(
            sum(
                row["expected_status"] == "ready"
                for row in canonical["records"]
            ),
            3,
        )

        self.assertEqual(
            {
                row["obligation_id"]
                for row in canonical["records"]
            },
            {
                row["obligation_id"]
                for row in self.request["records"]
            },
        )
