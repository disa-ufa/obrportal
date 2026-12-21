import inspect
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from app.services.competition_application_rules import CompetitionValidationError
from app.services.competition_role_scope_c41e import (
    GlobalRoleEvidence, MembershipProof, PARTICIPANT_ROLE,
)
from app.services.competition_draft_guard_c42a import (
    DraftWriteFacts, DraftWritePlan, OwnedDraftSnapshot, plan_draft_change,
)


class DraftGuardC42ATests(unittest.TestCase):
    def setUp(self):
        now = datetime(2027, 3, 5, 12, tzinfo=timezone.utc)
        self.user = "user-1"
        self.contest = "contest-2027"
        self.role = GlobalRoleEvidence(
            self.user, True, True, frozenset({PARTICIPANT_ROLE}),
        )
        self.proof = MembershipProof(
            self.user, self.contest, frozenset({PARTICIPANT_ROLE}), True,
        )
        self.facts = DraftWriteFacts(
            self.user, self.contest, True, True, self.role, self.proof,
            "registration", now - timedelta(days=1),
            now + timedelta(days=1), now, True, applications_enabled=True,
        )
        self.draft = OwnedDraftSnapshot(
            "draft-1", self.contest, self.user, "draft", 3,
        )

    def plan(self, facts=None, changes=None, version=None):
        return plan_draft_change(
            facts=self.facts if facts is None else facts,
            changes={"position": "  Учитель  "} if changes is None else changes,
            expected_version=version,
        )

    def denied(self, code, *, facts=None, changes=None, version=None):
        with self.assertRaises(CompetitionValidationError) as ctx:
            self.plan(facts=facts, changes=changes, version=version)
        self.assertEqual(ctx.exception.code, code)

    def test_new_draft_has_scoped_command_and_version_one(self):
        plan = self.plan()
        self.assertIsInstance(plan, DraftWritePlan)
        self.assertEqual(plan.operation, "create")
        self.assertEqual((plan.competition_id, plan.user_id), (self.contest, self.user))
        self.assertEqual(plan.projected_version, 1)
        self.assertIsNone(plan.application_id)
        self.assertEqual(dict(plan.normalized_fields), {"position": "Учитель"})

    def test_empty_create_draft_is_allowed(self):
        self.assertEqual(self.plan(changes={}).operation, "create")

    def test_existing_update_requires_matching_version(self):
        plan = self.plan(facts=replace(self.facts, existing=self.draft), version=3)
        self.assertEqual(plan.operation, "update")
        self.assertEqual(plan.projected_version, 4)
        self.assertEqual(plan.expected_version, 3)
        self.assertEqual(plan.application_id, "draft-1")

    def test_partial_update_preserves_unspecified_fields(self):
        plan = self.plan(
            facts=replace(self.facts, existing=self.draft),
            changes={"municipality": "  Уфа "}, version=3,
        )
        self.assertEqual(dict(plan.normalized_fields), {"municipality": "Уфа"})

    def test_explicit_null_is_preserved_for_field_clearing(self):
        plan = self.plan(
            facts=replace(self.facts, existing=self.draft),
            changes={"municipality": None}, version=3,
        )
        self.assertIsNone(dict(plan.normalized_fields)["municipality"])

    def test_no_account(self):
        self.denied("draft.account_inactive", facts=replace(self.facts, account_active=False))

    def test_truthy_account_rejected(self):
        self.denied("draft.account_inactive", facts=replace(self.facts, account_active="yes"))

    def test_email_unverified(self):
        self.denied("draft.email_unverified", facts=replace(self.facts, email_verified=False))

    def test_truthy_email_rejected(self):
        self.denied("draft.email_unverified", facts=replace(self.facts, email_verified="yes"))

    def test_missing_global_role(self):
        self.denied("draft.participant_role_missing", facts=replace(self.facts, global_roles=None))

    def test_admin_or_teacher_not_participant(self):
        role = replace(self.role, global_competition_roles=frozenset({"admin", "teacher", "learner_fl"}))
        self.denied("draft.participant_role_missing", facts=replace(self.facts, global_roles=role))

    def test_role_from_another_user_rejected(self):
        self.denied("draft.participant_role_missing", facts=replace(self.facts, global_roles=replace(self.role, user_id="stranger")))

    def test_role_evidence_inactive_rejected(self):
        self.denied("draft.participant_role_missing", facts=replace(self.facts, global_roles=replace(self.role, account_active=False)))

    def test_missing_membership(self):
        self.denied("draft.membership_not_verified", facts=replace(self.facts, membership=None))

    def test_membership_wrong_contest(self):
        self.denied("draft.membership_not_verified", facts=replace(self.facts, membership=replace(self.proof, competition_id="other")))

    def test_membership_wrong_user(self):
        self.denied("draft.membership_not_verified", facts=replace(self.facts, membership=replace(self.proof, user_id="stranger")))

    def test_membership_unverified(self):
        self.denied("draft.membership_not_verified", facts=replace(self.facts, membership=replace(self.proof, verified=False)))

    def test_membership_expert_only(self):
        self.denied("draft.membership_not_verified", facts=replace(self.facts, membership=replace(self.proof, verified_role_codes=frozenset({"competition_expert"}))))

    def test_review_open_and_final_closed(self):
        self.assertEqual(self.plan(facts=replace(self.facts, competition_status="review")).operation, "create")
        self.denied("draft.registration_closed", facts=replace(self.facts, competition_status="final"))
        self.denied("draft.registration_closed", facts=replace(self.facts, applications_enabled=False))

    def test_before_open(self):
        self.denied("draft.registration_closed", facts=replace(self.facts, evaluated_at=self.facts.applications_open_at - timedelta(seconds=1)))

    def test_at_open_inclusive(self):
        self.assertEqual(self.plan(facts=replace(self.facts, evaluated_at=self.facts.applications_open_at)).operation, "create")

    def test_at_close_exclusive(self):
        self.denied("draft.registration_closed", facts=replace(self.facts, evaluated_at=self.facts.applications_close_at))

    def test_window_missing(self):
        self.denied("draft.invalid_registration_window", facts=replace(self.facts, applications_open_at=None))

    def test_window_naive(self):
        self.denied("draft.invalid_registration_window", facts=replace(self.facts, evaluated_at=datetime(2027, 3, 5, 12)))

    def test_window_reversed(self):
        self.denied("draft.invalid_registration_window", facts=replace(self.facts, applications_open_at=self.facts.applications_close_at))

    def test_scope_invalid(self):
        self.denied("draft.invalid_scope", facts=replace(self.facts, competition_id=""))

    def test_owner_lookup_unknown_denied_for_create(self):
        self.denied("draft.ownership_unverified", facts=replace(self.facts, owner_lookup_verified=False))

    def test_owner_lookup_truthy_denied(self):
        self.denied("draft.ownership_unverified", facts=replace(self.facts, owner_lookup_verified="yes"))

    def test_existing_draft_belongs_to_another_user(self):
        self.denied("draft.ownership_mismatch", facts=replace(self.facts, existing=replace(self.draft, user_id="stranger")), version=3)

    def test_existing_draft_belongs_to_another_contest(self):
        self.denied("draft.ownership_mismatch", facts=replace(self.facts, existing=replace(self.draft, competition_id="different")), version=3)

    def test_submitted_draft_cannot_change(self):
        self.denied("application.not_editable", facts=replace(self.facts, existing=replace(self.draft, status="submitted")), version=3)

    def test_version_conflict_create(self):
        self.denied("draft.version_conflict", version=1)

    def test_version_conflict_update(self):
        self.denied("draft.version_conflict", facts=replace(self.facts, existing=self.draft), version=2)

    def test_version_missing_update(self):
        self.denied("draft.version_conflict", facts=replace(self.facts, existing=self.draft))

    def test_bool_version_not_an_int(self):
        self.denied("draft.invalid_expected_version", facts=replace(self.facts, existing=self.draft), version=True)

    def test_stored_version_invalid(self):
        self.denied("draft.invalid_stored_version", facts=replace(self.facts, existing=replace(self.draft, version=0)), version=1)

    def test_update_empty_change_rejected(self):
        self.denied("draft.empty_update", facts=replace(self.facts, existing=self.draft), changes={}, version=3)

    def test_unknown_fields_cannot_set_owners(self):
        self.denied("application.unknown_fields", changes={"user_id": "hacker"})

    def test_unknown_fields_cannot_set_version(self):
        self.denied("application.unknown_fields", changes={"version": 9})

    def test_fields_normalized_using_c32_rules(self):
        plan = self.plan(changes={"position": "  Учитель   информатики "})
        self.assertEqual(dict(plan.normalized_fields)["position"], "Учитель информатики")

    def test_no_io_or_writer_imports(self):
        source = inspect.getsource(__import__("app.services.competition_draft_guard_c42a", fromlist=["x"]))
        for forbidden in ("create_engine(", "create_all(", "session.commit(", "session.flush(", "APIRouter(", "get_db("):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
