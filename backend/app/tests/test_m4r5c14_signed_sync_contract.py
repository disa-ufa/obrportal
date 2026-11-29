"""M4.R5C.14: signed Mintrud sync safety contracts.

Pure tests: no DB connection, no HTTP writes, no external services.
"""
import ast
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
SYNC = APP / "services" / "mintrud_protocol_sync.py"
API = APP / "api" / "v1" / "mintrud_protocol_drafts.py"
SIGN = APP / "services" / "mintrud_protocol_signing.py"


def function(path, name):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == name
    ]
    if len(found) != 1:
        raise AssertionError(f"Expected exactly one function: {name}")
    return found[0]


class SignedSyncContract(unittest.TestCase):

    def test_recording_does_not_sync_or_sign(self):
        code = ast.unparse(function(
            API, "record_protocol_commission_check"
        ))
        self.assertIn("recorded_snapshot_sha256", code)
        self.assertIn("await session.commit()", code)
        self.assertNotIn("auto_sync_mintrud_after_signing(", code)
        self.assertNotIn("apply_mintrud_protocol_sync(", code)

    def test_signing_commits_before_auto_sync(self):
        code = ast.unparse(function(
            API, "confirm_protocol_paper_signature"
        ))
        self.assertIn("attest_signed_paper_protocol(", code)
        self.assertLess(
            code.index("await session.commit()"),
            code.index("await auto_sync_mintrud_after_signing(")
        )
        self.assertIn("RETRY_REQUIRED", code)
        self.assertIn("REVIEW_REQUIRED", code)

    def test_sync_scope_exactly_three_fields(self):
        tree = ast.parse(SYNC.read_text(encoding="utf-8"))
        assignments = [
            node for node in tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name)
                and target.id == "SOURCE_FIELDS"
                for target in node.targets
            )
        ]
        self.assertEqual(len(assignments), 1)
        self.assertEqual(ast.literal_eval(assignments[0].value), (
            "protocol_number",
            "knowledge_check_date",
            "knowledge_check_result",
        ))

    def test_unsigned_and_protected_records_are_blocked(self):
        node = function(SYNC, "_eligible")
        ns = {
            "SOURCE_FIELDS": (
                "protocol_number",
                "knowledge_check_date",
                "knowledge_check_result",
            ),
            "PERMITTED_OBLIGATION_STATUSES": frozenset({
                "pending_data"
            })
        }
        module = ast.Module(body=[node], type_ignores=[])
        exec(compile(module, "<eligible>", "exec"), ns)
        eligible = ns["_eligible"]

        base = {
            "structural_issues": [],
            "history_reasons": [],
            "conflict_fields": [],
            "verdict": "missing_target_fields",
            "fields": {
                "protocol_number": {"source": "888"},
                "knowledge_check_date": {"source": "2026-11-19"},
                "knowledge_check_result": {"source": "satisfactory"},
            },
        }

        self.assertEqual(
            eligible(base, "pending_data", False)[0], False
        )
        self.assertEqual(
            eligible(base, "pending_data", True),
            (True, "can_fill_empty")
        )
        self.assertFalse(eligible(base, "approved", True)[0])
        self.assertFalse(eligible(base, "exported", True)[0])

        for changed in (
            {"history_reasons": ["approval"]},
            {"structural_issues": ["invalid_links"]},
            {"conflict_fields": ["protocol_number"]},
        ):
            self.assertFalse(
                eligible({**base, **changed}, "pending_data", True)[0]
            )

    def test_writer_requires_signed_source_and_atomic_fill(self):
        code = ast.unparse(function(
            SYNC, "apply_mintrud_protocol_sync"
        ))
        self.assertIn("require_signed_protocol(protocol)", code)
        self.assertIn("with_for_update()", code)
        self.assertIn("on_conflict_do_update(", code)
        self.assertIn("func.coalesce(", code)
        self.assertIn("expected_plan_token", code)
        self.assertIn(
            "admin.mintrud_protocol_registry_fields_synced", code
        )
        self.assertNotIn(
            "create_mintrud_registry_submission_batch(", code
        )

    def test_replay_is_checked_before_new_sync_plan(self):
        code = ast.unparse(function(
            SYNC, "auto_sync_mintrud_after_signing"
        ))
        self.assertIn("require_signed_protocol(protocol)", code)
        self.assertIn("REPLAY_NO_WRITES", code)
        self.assertLess(
            code.index("previous = await session.scalar("),
            code.index("plan = await build_mintrud_sync_plan(")
        )
        self.assertIn("await apply_mintrud_protocol_sync(", code)

    def test_signed_attestation_hash_guard(self):
        code = ast.unparse(function(
            SIGN, "require_signed_protocol"
        ))
        self.assertIn("require_recorded_snapshot(protocol)", code)
        self.assertIn("signed_source_sha256", code)
        self.assertIn("signed_at", code)


if __name__ == "__main__":
    unittest.main()