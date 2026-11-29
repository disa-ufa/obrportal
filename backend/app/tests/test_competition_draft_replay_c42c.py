"""Offline-only tests for proposed durable replay receipts; no DB IO."""
from dataclasses import replace
from datetime import datetime, timezone
import unittest

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.services.competition_application_rules import CompetitionValidationError
from app.services.competition_draft_guard_c42a import DraftWritePlan
from app.services import competition_draft_replay_c42c as s


def plan(**kwargs):
    p = DraftWritePlan(operation="create", competition_id="contest-2027", user_id="u-1",
                       application_id=None, expected_version=None, projected_version=1,
                       normalized_fields=(("position", "Учитель"),))
    return replace(p, **kwargs)


def identity(*, key="ABCDEF1234567890", competition_id="contest-2027",
             user_id="u-1", fields=None, expected_version=None):
    return s.make_draft_request_identity(
        competition_id=competition_id, user_id=user_id,
        changes=fields if fields is not None else {"position": "Учитель"},
        expected_version=expected_version, idempotency_key=key,
    )


def snapshot(i=None):
    i = i or identity()
    return dict(id="app-1", competition_id=i.competition_id, user_id=i.user_id,
                status="draft", version=1, position="Учитель",
                organization_name=None, municipality=None)


def saved(i=None, **kwargs):
    i = i or identity()
    data = dict(id="receipt-1", competition_id=i.competition_id, user_id=i.user_id,
                key_sha256=i.key_sha256, request_sha256=i.request_sha256,
                state="completed", event_id="event-1", event_type="draft_created", application_id="app-1",
                application_version=1, completed_at=datetime.now(timezone.utc),
                response_snapshot=snapshot(i))
    return {**data, **kwargs}


def sql(stmt):
    return str(stmt.compile(dialect=postgresql.dialect()))


class DraftReplayC42CTests(unittest.TestCase):
    def denied(self, code, f, *args, **kwargs):
        with self.assertRaises(CompetitionValidationError) as result:
            f(*args, **kwargs)
        self.assertEqual(result.exception.code, code)

    def test_table_unregistered(self):
        self.assertIs(s.SCHEMA_DEPLOYED, False)
        self.assertIs(s.EXECUTOR_ENABLED, False)
        self.assertIs(s.POSTGRESQL_CONCURRENCY_QUALIFIED, False)

    def test_ddl(self):
        ddl = sql(CreateTable(s.draft_receipts))
        for token in ("CREATE TABLE competition_draft_request_receipts", "JSONB",
                      "uq_cdr_contest_user_key", "fk_cdr_exact_owner", "fk_cdr_audit_event"):
            self.assertIn(token, ddl)

    def test_unique_scope(self):
        uq = [c for c in s.draft_receipts.constraints if getattr(c, "name", "") == "uq_cdr_contest_user_key"]
        self.assertEqual(len(uq), 1)
        self.assertEqual({c.name for c in uq[0].columns}, {"competition_id", "user_id", "key_sha256"})

    def test_consistent_hash(self):
        self.assertEqual(identity(), identity())

    def test_no_plain_key(self):
        self.assertNotIn("ABCDEF1234567890", repr(identity()))
        self.assertNotIn("ABCDEF1234567890", sql(s.reservation_sql(identity())))

    def test_key_change(self):
        self.assertNotEqual(identity().key_sha256, identity(key="ABCDEF1234567891").key_sha256)
        self.assertEqual(identity().request_sha256, identity(key="ABCDEF1234567891").request_sha256)

    def test_payload_change(self):
        self.assertNotEqual(identity().request_sha256, identity(fields={"position":"Мастер"}).request_sha256)

    def test_version_change(self):
        a = identity(expected_version=1)
        b = identity(expected_version=2)
        self.assertNotEqual(a.request_sha256, b.request_sha256)

    def test_user_change(self):
        self.assertNotEqual(identity().request_sha256, identity(user_id="u-2").request_sha256)

    def test_contest_change(self):
        self.assertNotEqual(identity().request_sha256, identity(competition_id="contest-2028").request_sha256)

    def test_key_short(self):
        self.denied("draft.replay.invalid_key", s.make_draft_request_identity, competition_id="contest-2027", user_id="u-1", changes={"position":"Учитель"}, expected_version=None, idempotency_key="short")

    def test_key_injection(self):
        self.denied("draft.replay.invalid_key", s.make_draft_request_identity, competition_id="contest-2027", user_id="u-1", changes={"position":"Учитель"}, expected_version=None, idempotency_key="ABCDEF1234\n567890")

    def test_key_nonascii(self):
        self.denied("draft.replay.invalid_key", s.make_draft_request_identity, competition_id="contest-2027", user_id="u-1", changes={"position":"Учитель"}, expected_version=None, idempotency_key="КЛЮЧ123456789012")

    def test_bad_version_input(self):
        self.denied("draft.replay.invalid_version", s.make_draft_request_identity,
                    competition_id="contest-2027", user_id="u-1",
                    changes={"position":"Учитель"}, expected_version=True,
                    idempotency_key="ABCDEF1234567890")

    def test_receipt_fingerprint_survives_state_change(self):
        # The SAME original request stays fingerprintable after its draft was
        # created and the DB state changed from 'missing' to 'draft'.
        before = identity(expected_version=None)
        after = identity(expected_version=None)
        self.assertEqual(before, after)

    def test_plan_binding_mismatch(self):
        self.denied("draft.replay.plan_mismatch", s.assert_plan_matches_request,
                    identity=identity(), plan=plan(user_id="someone-else"),
                    changes={"position":"Учитель"}, expected_version=None)

    def test_valid_plan_binding(self):
        self.assertIsNone(s.assert_plan_matches_request(
            identity=identity(), plan=plan(),
            changes={"position":"Учитель"}, expected_version=None))

    def test_reserved_sql_unique_conflict(self):
        text = sql(s.reservation_sql(identity()))
        self.assertIn("ON CONFLICT ON CONSTRAINT uq_cdr_contest_user_key DO NOTHING", text)
        self.assertIn("RETURNING competition_draft_request_receipts.id", text)

    def test_locked_lookup(self):
        text = sql(s.scoped_receipt_lock_sql(identity()))
        self.assertIn("FOR UPDATE", text)
        for name in ("competition_id", "user_id", "key_sha256"):
            self.assertIn(name, text)

    def test_finalize_sql_scoped(self):
        text = sql(s.completion_sql(identity=identity(), receipt_id="receipt-1",
                                    event_id="event-1", event_type="draft_created", operation="create", response_snapshot=snapshot()))
        self.assertIn("UPDATE competition_draft_request_receipts SET", text)
        self.assertIn("request_sha256", text)
        self.assertIn("RETURNING competition_draft_request_receipts.id", text)

    def test_wrong_response_owner(self):
        data = snapshot(); data["user_id"] = "u-2"
        self.denied("draft.replay.invalid_snapshot", s.completion_sql, identity=identity(), receipt_id="r-1", event_id="e-1", event_type="draft_created", operation="create", response_snapshot=data)

    def test_wrong_response_state(self):
        data = snapshot(); data["status"] = "submitted"
        self.denied("draft.replay.invalid_snapshot", s.completion_sql, identity=identity(), receipt_id="r-1", event_id="e-1", event_type="draft_created", operation="create", response_snapshot=data)

    def test_bool_version(self):
        data = snapshot(); data["version"] = True
        self.denied("draft.replay.invalid_snapshot", s.completion_sql, identity=identity(), receipt_id="r-1", event_id="e-1", event_type="draft_created", operation="create", response_snapshot=data)

    def test_extra_response_field(self):
        data = snapshot(); data["is_admin"] = True
        self.denied("draft.replay.invalid_snapshot", s.completion_sql, identity=identity(), receipt_id="r-1", event_id="e-1", event_type="draft_created", operation="create", response_snapshot=data)

    def test_bad_event_id(self):
        self.denied("draft.replay.invalid_result_id", s.completion_sql, identity=identity(), receipt_id="r-1", event_id="", event_type="draft_created", operation="create", response_snapshot=snapshot())

    def test_disallowed_event_type(self):
        self.denied("draft.replay.invalid_event_type", s.completion_sql, identity=identity(), receipt_id="r-1", event_id="e-1", event_type="application_submitted", operation="create", response_snapshot=snapshot())

    def test_replay_wrong_event_type(self):
        self.denied("draft.replay.invalid_saved_receipt", s.adjudicate_saved_receipt, identity=identity(), saved=saved(event_type="application_submitted"))

    def test_finalize_update_event_is_allowed(self):
        i = identity(expected_version=1)
        snap = snapshot(i); snap["version"] = 2
        result = s.completion_sql(identity=i, receipt_id="r-1", event_id="e-1", event_type="draft_updated", operation="update", response_snapshot=snap)
        self.assertIn("draft_updated", result.compile(dialect=postgresql.dialect()).params.values())

    def test_replay_success(self):
        self.assertEqual(s.adjudicate_saved_receipt(identity=identity(), saved=saved()), snapshot())

    def test_replay_copy(self):
        original = saved(); result = s.adjudicate_saved_receipt(identity=identity(), saved=original)
        result["position"] = "Другое"
        self.assertEqual(original["response_snapshot"]["position"], "Учитель")

    def test_foreign_user(self):
        self.denied("draft.replay.scope_mismatch", s.adjudicate_saved_receipt, identity=identity(), saved=saved(user_id="u-2"))

    def test_foreign_competition(self):
        self.denied("draft.replay.scope_mismatch", s.adjudicate_saved_receipt, identity=identity(), saved=saved(competition_id="other"))

    def test_reused_key_different_request(self):
        self.denied("draft.replay.key_conflict", s.adjudicate_saved_receipt, identity=identity(), saved=saved(request_sha256="1"*64))

    def test_incomplete_receipt(self):
        self.denied("draft.replay.incomplete", s.adjudicate_saved_receipt, identity=identity(), saved=saved(state="reserved"))

    def test_bad_application_id(self):
        self.denied("draft.replay.invalid_saved_receipt", s.adjudicate_saved_receipt, identity=identity(), saved=saved(application_id="other"))

    def test_bad_version(self):
        self.denied("draft.replay.invalid_saved_receipt", s.adjudicate_saved_receipt, identity=identity(), saved=saved(application_version=2))

    def test_naive_timestamp(self):
        self.denied("draft.replay.invalid_saved_receipt", s.adjudicate_saved_receipt, identity=identity(), saved=saved(completed_at=datetime(2026, 11, 23)))

    def test_invalid_identity(self):
        self.denied("draft.replay.invalid_identity", s.reservation_sql, replace(identity(), key_sha256="invalid"))

if __name__ == "__main__":
    unittest.main()
