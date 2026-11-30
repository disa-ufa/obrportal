"""Offline C4.2B SQL compilation tests; do not contact a database."""
import inspect
import unittest
from dataclasses import replace

from sqlalchemy.dialects import postgresql

from app.services.competition_application_rules import CompetitionValidationError
from app.services.competition_draft_guard_c42a import DraftWritePlan
from app.services import competition_draft_cas_sql_c42b as subject


def create_plan(**overrides):
    p = DraftWritePlan(
        operation="create", competition_id="contest-2027", user_id="u-1",
        application_id=None, expected_version=None, projected_version=1,
        normalized_fields=(("position", "Учитель"),),
    )
    return replace(p, **overrides)


def update_plan(**overrides):
    return replace(replace(create_plan(), operation="update", application_id="app-1",
                           expected_version=3, projected_version=4), **overrides)


def sql(statement):
    return str(statement.compile(dialect=postgresql.dialect()))


class DraftCasSqlC42BTests(unittest.TestCase):
    def fails(self, plan, code):
        with self.assertRaises(CompetitionValidationError) as ctx:
            subject.prepare_draft_cas_sql(plan)
        self.assertEqual(ctx.exception.code, code)

    def test_compile_create_scoped_insert(self):
        s = sql(subject.prepare_draft_cas_sql(create_plan()).mutation)
        self.assertIn("INSERT INTO competition_applications", s)
        self.assertIn("competition_id", s)
        self.assertIn("user_id", s)
        self.assertIn("new_application_id", s)
        self.assertIn("RETURNING competition_applications.id", s)

    def test_create_without_fields_allowed(self):
        b = subject.prepare_draft_cas_sql(create_plan(normalized_fields=()))
        self.assertEqual(b.event_type, "draft_created")
        self.assertNotIn("position", str(b.mutation.compile(dialect=postgresql.dialect())).split("VALUES")[0])

    def test_create_application_id_must_be_generated(self):
        self.fails(create_plan(application_id="client-id"), "draft.sql.invalid_create")

    def test_create_version_is_one(self):
        self.fails(create_plan(projected_version=2), "draft.sql.invalid_create")

    def test_create_expected_version_absent(self):
        self.fails(create_plan(expected_version=1), "draft.sql.invalid_create")

    def test_create_bool_projected_version_denied(self):
        self.fails(create_plan(projected_version=True), "draft.sql.invalid_create")

    def test_update_has_owner_competition_status_cas(self):
        statement = subject.prepare_draft_cas_sql(update_plan()).mutation
        s = sql(statement)
        for column in ("competition_applications.id", "competition_applications.user_id",
                       "competition_applications.competition_id", "competition_applications.status",
                       "competition_applications.version"):
            self.assertIn(column, s)
        self.assertIn("UPDATE competition_applications SET", s)
        self.assertIn("version +", s)
        self.assertIn(" RETURNING ", s)
        self.assertEqual(subject.prepare_draft_cas_sql(update_plan()).event_type,
                         "draft_updated")

    def test_update_expected_version_required(self):
        self.fails(update_plan(expected_version=None), "draft.sql.invalid_version")

    def test_update_bool_version_denied(self):
        self.fails(update_plan(expected_version=True), "draft.sql.invalid_version")

    def test_update_future_projected_version_denied(self):
        self.fails(update_plan(projected_version=5), "draft.sql.invalid_projected_version")

    def test_update_requires_valid_app_id(self):
        self.fails(update_plan(application_id="  "), "draft.sql.invalid_application_id")

    def test_update_requires_nonempty_change(self):
        self.fails(update_plan(normalized_fields=()), "draft.sql.empty_update")

    def test_create_and_update_require_valid_scope(self):
        for p in (create_plan(user_id=""), update_plan(competition_id="bad\ncontest")):
            self.fails(p, "draft.sql.invalid_scope")

    def test_unknown_operation_denied(self):
        self.fails(create_plan(operation="submit"), "draft.sql.invalid_operation")

    def test_invalid_plan_denied(self):
        self.fails(None, "draft.sql.invalid_plan")

    def test_unknown_column_denied(self):
        self.fails(create_plan(normalized_fields=(("status", "submitted"),)),
                   "draft.sql.invalid_fields")

    def test_owner_override_denied(self):
        self.fails(create_plan(normalized_fields=(("user_id", "other"),)),
                   "draft.sql.invalid_fields")

    def test_version_override_denied(self):
        self.fails(update_plan(normalized_fields=(("version", "999"),)),
                   "draft.sql.invalid_fields")

    def test_duplicate_fields_denied(self):
        self.fails(update_plan(normalized_fields=(("position", "one"), ("position", "two"))),
                   "draft.sql.invalid_fields")

    def test_not_normalized_denied(self):
        self.fails(update_plan(normalized_fields=(("position", "  Тест  "),)),
                   "draft.sql.not_normalized")

    def test_too_long_denied(self):
        self.fails(create_plan(normalized_fields=(("position", "X" * 256),)),
                   "position.too_long")

    def test_not_canonical_order_denied(self):
        self.fails(create_plan(normalized_fields=(("position", "У"),
                                                 ("municipality", "Уфа"))),
                   "draft.sql.not_canonical")

    def test_bad_tuple_denied(self):
        self.fails(create_plan(normalized_fields=(("position", "У", "extra"),)),
                   "draft.sql.invalid_fields")

    def test_read_after_is_exact_user_contest_and_returned_id(self):
        s = sql(subject.prepare_draft_cas_sql(update_plan()).read_after)
        self.assertIn("persisted_application_id", s)
        self.assertIn("competition_applications.user_id", s)
        self.assertIn("competition_applications.competition_id", s)
        self.assertIn("SELECT", s)

    def test_audit_created_exact_actor_and_status(self):
        s = subject.prepare_draft_cas_sql(create_plan()).audit_insert(
            persisted_application_id="server-app")
        text = sql(s)
        self.assertIn("INSERT INTO competition_application_events", text)
        self.assertIn("new_event_id", text)
        params = s.compile(dialect=postgresql.dialect()).params
        self.assertEqual(params["actor_user_id"], "u-1")
        self.assertEqual(params["event_type"], "draft_created")
        self.assertIsNone(params["previous_status"])
        self.assertEqual(params["new_status"], "draft")

    def test_audit_updated_same_application(self):
        b = subject.prepare_draft_cas_sql(update_plan())
        statement = b.audit_insert(persisted_application_id="app-1")
        params = statement.compile(dialect=postgresql.dialect()).params
        self.assertEqual(params["event_type"], "draft_updated")
        self.assertEqual(params["previous_status"], "draft")

    def test_audit_updated_foreign_application_denied(self):
        b = subject.prepare_draft_cas_sql(update_plan())
        with self.assertRaises(CompetitionValidationError) as ctx:
            b.audit_insert(persisted_application_id="other-app")
        self.assertEqual(ctx.exception.code, "draft.sql.persisted_id_mismatch")

    def test_audit_missing_returned_id_denied(self):
        b = subject.prepare_draft_cas_sql(create_plan())
        with self.assertRaises(CompetitionValidationError) as ctx:
            b.audit_insert(persisted_application_id="")
        self.assertEqual(ctx.exception.code, "draft.sql.invalid_persisted_id")

    def test_null_clear_field_preserved(self):
        b = subject.prepare_draft_cas_sql(update_plan(normalized_fields=(("municipality", None),)))
        params = b.mutation.compile(dialect=postgresql.dialect()).params
        self.assertIn(None, params.values())

    def test_update_does_not_change_unmentioned_columns(self):
        s = sql(subject.prepare_draft_cas_sql(update_plan()).mutation)
        set_clause = s.split(" SET ", 1)[1].split(" WHERE ", 1)[0]
        self.assertNotIn("municipality", set_clause)
        self.assertNotIn("organization_name", set_clause)

    def test_capability_flags_hard_disabled(self):
        self.assertIs(subject.LIVE_WRITER_ENABLED, False)
        self.assertIs(subject.PERSISTENT_REPLAY_RECEIPTS_ENABLED, False)
        self.assertIs(subject.PG_CONCURRENCY_QUALIFIED, False)

    def test_no_session_connection_or_commit(self):
        source = inspect.getsource(subject)
        for token in ("session.execute(", "await session.", "create_engine(",
                      "metadata.create_all(", "router =", "@router."):
            self.assertNotIn(token, source)


if __name__ == "__main__":
    unittest.main()
