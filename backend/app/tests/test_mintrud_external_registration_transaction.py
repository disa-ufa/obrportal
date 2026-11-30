import unittest
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

from app.services.mintrud_external_registration_transaction import (
    ExternalRegistrationTransactionError,
    build_staging_bundle,
    stage_locked_obligations,
    execute_rollback_only,
)


def uid(n):
    return str(UUID(int=n))


def fixture():
    from app.services.mintrud_external_registration_evidence import (
        REQUIRED_ARTIFACTS,
        build_evidence_manifest,
    )

    records = []
    rows = []
    obligations = []

    statuses = (
        ["approved"] * 17
        + ["pending_data"] * 55
        + ["ready"] * 3
    )

    recorded_at = datetime(
        2026, 11, 25, 12, 0, tzinfo=timezone.utc
    )

    for i, status in enumerate(statuses, 1):
        approved = status == "approved"

        identity = {
            "member_id": uid(1000 + i),
            "enrollment_id": uid(2000 + i),
            "obligation_id": uid(3000 + i),
        }

        approval_event = uid(4000 + i) if approved else None
        fingerprint = "a" * 64 if approved else None

        records.append({
            **identity,
            "external_id": str(100000000 + i),
            "expected_status": status,
            "expected_approval_event_id": approval_event,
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
            "approval_event_id": approval_event,
            "approval_fingerprint": fingerprint,
            "approved_at": recorded_at if approved else None,
            "submission_attempt_count": 0,
            "batch_item_count": 0,
        })

        obligations.append(SimpleNamespace(
            id=identity["obligation_id"],
            enrollment_id=identity["enrollment_id"],
            registry="mintrud",
            status=status,
            external_id=None,
            submitted_at=None,
            accepted_at=None,
            approved_by_user_id=uid(2) if approved else None,
            approved_at=recorded_at if approved else None,
            approval_snapshot_json={"synthetic": True} if approved else None,
            approval_fingerprint=fingerprint,
            approval_event_id=approval_event,
            approval_invalidated_at=None,
            approval_invalidation_reason=None,
            readiness_errors=["synthetic"] if status == "pending_data" else [],
        ))

    return {
        "bundle_inputs": {
            "protocol_id": uid(1),
            "external_set_id": "12345678",
            "registered_on": "2026-11-25",
            "manifest": build_evidence_manifest({
                key: "b" * 64 for key in REQUIRED_ARTIFACTS
            }),
            "actor_user_id": uid(2),
            "operation_id": "12345678-1234-4234-8234-123456789abc",
            "recorded_at": recorded_at,
            "records": records,
            "current_rows": rows,
            "existing_external_ids": [],
        },
        "obligations": obligations,
    }


class MemoryTrialAdapter:
    """Synthetic unit-test double; NOT a PostgreSQL adapter."""

    def __init__(self, failure=None):
        self.evidence = fixture()
        self.original = deepcopy(self.evidence["obligations"])
        self.active = False
        self.failure = failure
        self.audit = []
        self.rollback_count = 0
        self.commit_count = 0
        self.flush_count = 0

    def in_transaction(self):
        return self.active

    async def begin_verified_local_trial(self):
        self.active = True
        if self.failure == "begin":
            raise RuntimeError("synthetic_begin_failure")

    async def load_locked_evidence(self, request):
        if self.failure == "load":
            raise RuntimeError("synthetic_load_failure")
        return self.evidence

    async def stage_audit_events(self, events):
        self.audit.extend(events)
        if self.failure == "audit":
            raise RuntimeError("synthetic_audit_failure")

    async def flush(self):
        self.flush_count += 1
        if self.failure == "flush":
            raise RuntimeError("synthetic_flush_failure")

    async def verify_staged_state(self, *, bundle):
        if self.failure == "verify":
            return False

        return (
            len(self.audit) == 76
            and all(
                row.status == "accepted"
                and row.external_id is not None
                for row in self.evidence["obligations"]
            )
        )

    async def rollback(self):
        self.rollback_count += 1
        self.evidence["obligations"] = deepcopy(self.original)
        self.audit.clear()
        self.active = False

    async def commit(self):
        self.commit_count += 1
        raise AssertionError("COMMIT_MUST_NEVER_BE_CALLED")


class TransactionStageTests(unittest.TestCase):

    def setup_bundle(self):
        e = fixture()
        return (
            build_staging_bundle(**e["bundle_inputs"]),
            e["obligations"],
        )

    def test_stage_all_75(self):
        bundle, rows = self.setup_bundle()
        result = stage_locked_obligations(
            bundle=bundle, obligations=rows
        )
        self.assertEqual(result["staged_records"], 75)
        self.assertEqual(result["preserved_approvals"], 17)
        self.assertEqual(result["audit_events"], 76)
        self.assertFalse(result["commit_authorized"])

    def test_only_expected_fields_changed(self):
        bundle, rows = self.setup_bundle()
        before = deepcopy(rows)

        stage_locked_obligations(
            bundle=bundle, obligations=rows
        )

        for current, previous in zip(rows, before):
            changed = {
                key for key, value in vars(current).items()
                if value != getattr(previous, key)
            }
            self.assertEqual(
                changed, {"status", "external_id", "accepted_at"}
            )

    def test_no_invented_submission_timestamp(self):
        bundle, rows = self.setup_bundle()
        stage_locked_obligations(
            bundle=bundle, obligations=rows
        )
        self.assertTrue(
            all(row.submitted_at is None for row in rows)
        )

    def test_changed_last_row_denies_before_mutation(self):
        bundle, rows = self.setup_bundle()
        rows[-1].status = "accepted"
        before = deepcopy(rows)

        with self.assertRaises(ExternalRegistrationTransactionError):
            stage_locked_obligations(
                bundle=bundle, obligations=rows
            )

        self.assertEqual(rows, before)

    def test_wrong_audit_number_denied(self):
        bundle, rows = self.setup_bundle()

        bundle["audit"]["record_events"][-1]["payload"][
            "external_id"
        ] = "999999999"

        before = deepcopy(rows)

        with self.assertRaises(ExternalRegistrationTransactionError):
            stage_locked_obligations(
                bundle=bundle, obligations=rows
            )

        self.assertEqual(rows, before)

    def test_missing_locked_row_denied(self):
        bundle, rows = self.setup_bundle()
        rows.pop()

        with self.assertRaises(ExternalRegistrationTransactionError):
            stage_locked_obligations(
                bundle=bundle, obligations=rows
            )

    def test_missing_approval_snapshot_denied(self):
        bundle, rows = self.setup_bundle()
        rows[0].approval_snapshot_json = None

        with self.assertRaises(ExternalRegistrationTransactionError):
            stage_locked_obligations(
                bundle=bundle, obligations=rows
            )

    def test_fabricated_history_denied(self):
        bundle, rows = self.setup_bundle()
        bundle["plan"]["changes"][-1]["create_approval"] = True

        with self.assertRaises(ExternalRegistrationTransactionError):
            stage_locked_obligations(
                bundle=bundle, obligations=rows
            )


class TransactionRollbackTests(
    unittest.IsolatedAsyncioTestCase
):

    async def test_success_still_rolls_back(self):
        adapter = MemoryTrialAdapter()

        result = await execute_rollback_only(
            adapter=adapter,
            request={},
        )

        self.assertEqual(result["staged_records"], 75)
        self.assertTrue(result["rollback_completed"])
        self.assertFalse(result["committed"])
        self.assertEqual(adapter.rollback_count, 1)
        self.assertEqual(adapter.commit_count, 0)
        self.assertEqual(adapter.flush_count, 1)
        self.assertEqual(adapter.audit, [])
        self.assertEqual(
            adapter.evidence["obligations"], adapter.original
        )

    async def test_all_failure_stages_roll_back(self):
        for phase in (
            "begin", "load", "audit", "flush", "verify"
        ):
            with self.subTest(phase=phase):
                adapter = MemoryTrialAdapter(failure=phase)

                with self.assertRaises(
                    (RuntimeError, ExternalRegistrationTransactionError)
                ):
                    await execute_rollback_only(
                        adapter=adapter,
                        request={},
                    )

                self.assertEqual(adapter.rollback_count, 1)
                self.assertEqual(adapter.commit_count, 0)
                self.assertEqual(adapter.audit, [])
                self.assertFalse(adapter.active)
                self.assertEqual(
                    adapter.evidence["obligations"],
                    adapter.original,
                )

    async def test_existing_transaction_denied(self):
        adapter = MemoryTrialAdapter()
        adapter.active = True

        with self.assertRaises(
            ExternalRegistrationTransactionError
        ):
            await execute_rollback_only(
                adapter=adapter,
                request={},
            )

        self.assertEqual(adapter.commit_count, 0)
        self.assertEqual(adapter.rollback_count, 0)


if __name__ == "__main__":
    unittest.main()
