"""C4.1E isolated tests: no live database, containers, network or writes."""

import unittest
from dataclasses import replace
from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.services.competition_role_scope_c41e import (
    COMMITTEE_ROLE, COMPETITION_ROLE_CODES, EXPERT_ROLE, PARTICIPANT_ROLE,
    GlobalRoleEvidence, MembershipProof, assess_competition_role_scope,
    global_competition_roles_query, load_global_competition_role_evidence,
)


USER_ID = "f8020e9a-76fa-4fb7-a30c-8423b512df7a"
OTHER_ID = "a90da27c-862b-40ba-b87e-acfc112581f1"
CONTEST_ID = "contest-2027"


def evidence(roles=None, **kwargs):
    defaults = dict(user_id=USER_ID, account_active=True,
                    email_verified=True, global_competition_roles=frozenset(roles or []))
    defaults.update(kwargs)
    return GlobalRoleEvidence(**defaults)


def proof(roles=None, **kwargs):
    defaults = dict(user_id=USER_ID, competition_id=CONTEST_ID,
                    verified_role_codes=frozenset(roles or []), verified=True)
    defaults.update(kwargs)
    return MembershipProof(**defaults)


class FakeResult:
    def __init__(self, roles):
        self.roles = roles

    def all(self):
        return [(r,) for r in self.roles]


class FakeAsyncSession:
    def __init__(self, roles=()):
        self.roles = roles
        self.executed = []

    async def execute(self, statement):
        self.executed.append(statement)
        return FakeResult(self.roles)


class CompetitionRoleScopeRulesTests(unittest.TestCase):
    def assert_no_write_flags(self, decision):
        for name in (
            'can_create_application', 'can_update_application',
            'can_upload_materials', 'can_submit_application',
            'can_assess_submission', 'can_manage_competition',
        ):
            self.assertFalse(getattr(decision, name), name)

    def test_known_role_codes_do_not_reuse_learner_or_admin(self):
        self.assertEqual(COMPETITION_ROLE_CODES, frozenset({
            'competition_participant', 'competition_expert', 'competition_committee',
        }))

    def test_no_role_denied(self):
        d = assess_competition_role_scope(global_roles=evidence(), competition_id=CONTEST_ID)
        self.assertEqual(d.state, 'no_competition_role')
        self.assert_no_write_flags(d)

    def test_learner_teacher_admin_are_not_competition_roles(self):
        d = assess_competition_role_scope(global_roles=evidence({'learner_fl', 'teacher', 'admin'}), competition_id=CONTEST_ID)
        self.assertEqual(d.state, 'no_competition_role')

    def test_role_alone_cannot_grant_access(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id=CONTEST_ID)
        self.assertEqual(d.state, 'membership_unverified')
        self.assertEqual(d.confirmed_role_codes, ())
        self.assert_no_write_flags(d)

    def test_explicit_false_membership_is_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}, verified=False))
        self.assertEqual(d.state, 'membership_unverified')

    def test_truthy_membership_does_not_grant_access(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}, verified='yes'))
        self.assertEqual(d.state, 'membership_unverified')

    def test_wrong_user_scope_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}, user_id=OTHER_ID))
        self.assertEqual(d.state, 'membership_unverified')

    def test_wrong_contest_scope_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}, competition_id='contest-2026'))
        self.assertEqual(d.state, 'membership_unverified')

    def test_empty_contest_id_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id='  ', membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.state, 'competition_scope_missing')

    def test_missing_user_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}, user_id=''), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.state, 'not_authenticated')

    def test_inactive_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}, account_active=False), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.state, 'not_authenticated')

    def test_truthy_active_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}, account_active='true'), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.state, 'not_authenticated')

    def test_email_unverified_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}, email_verified=False), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.state, 'email_verification_required')

    def test_scope_role_mismatch_denied(self):
        d = assess_competition_role_scope(global_roles=evidence({EXPERT_ROLE}), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.state, 'role_scope_mismatch')

    def test_multi_role_scope_only_reveals_matching_role(self):
        d = assess_competition_role_scope(global_roles=evidence({EXPERT_ROLE, PARTICIPANT_ROLE}), competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.confirmed_role_codes, (PARTICIPANT_ROLE,))
        self.assertEqual(d.state, 'roles_confirmed_read_only')
        self.assert_no_write_flags(d)

    def test_committee_does_not_inherit_admin(self):
        d = assess_competition_role_scope(global_roles=evidence({'admin', COMMITTEE_ROLE}), competition_id=CONTEST_ID, membership=proof({COMMITTEE_ROLE}))
        self.assertEqual(d.confirmed_role_codes, (COMMITTEE_ROLE,))
        self.assert_no_write_flags(d)

    def test_multi_role_confirmed_still_read_only(self):
        d = assess_competition_role_scope(global_roles=evidence(COMPETITION_ROLE_CODES), competition_id=CONTEST_ID, membership=proof(COMPETITION_ROLE_CODES))
        self.assertEqual(set(d.confirmed_role_codes), set(COMPETITION_ROLE_CODES))
        self.assert_no_write_flags(d)

    def test_unknown_membership_role_ignored(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id=CONTEST_ID, membership=proof({'admin', 'learner_fl'}))
        self.assertEqual(d.state, 'role_scope_mismatch')

    def test_invalid_snapshot_denied(self):
        d = assess_competition_role_scope(global_roles={'roles': [PARTICIPANT_ROLE]}, competition_id=CONTEST_ID, membership=proof({PARTICIPANT_ROLE}))
        self.assertEqual(d.state, 'invalid_evidence')

    def test_unverified_ownership_cannot_be_inferred(self):
        d = assess_competition_role_scope(global_roles=evidence({PARTICIPANT_ROLE}), competition_id=CONTEST_ID, membership=None)
        self.assertEqual(d.confirmed_role_codes, ())
        self.assert_no_write_flags(d)


class CompetitionRoleReadQueryTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_user_no_query(self):
        s = FakeAsyncSession([PARTICIPANT_ROLE])
        evidence = await load_global_competition_role_evidence(user=None, session=s)
        self.assertEqual(evidence.global_competition_roles, frozenset())
        self.assertEqual(len(s.executed), 0)

    async def test_inactive_user_no_query(self):
        s = FakeAsyncSession([PARTICIPANT_ROLE])
        evidence = await load_global_competition_role_evidence(user=SimpleNamespace(id=USER_ID, is_active=False, is_email_verified=True), session=s)
        self.assertEqual(evidence.global_competition_roles, frozenset())
        self.assertEqual(len(s.executed), 0)

    async def test_unverified_user_no_query(self):
        s = FakeAsyncSession([PARTICIPANT_ROLE])
        evidence = await load_global_competition_role_evidence(user=SimpleNamespace(id=USER_ID, is_active=True, is_email_verified=False), session=s)
        self.assertEqual(evidence.global_competition_roles, frozenset())
        self.assertEqual(len(s.executed), 0)

    async def test_truthy_active_user_no_query(self):
        s = FakeAsyncSession([PARTICIPANT_ROLE])
        evidence = await load_global_competition_role_evidence(user=SimpleNamespace(id=USER_ID, is_active='true', is_email_verified=True), session=s)
        self.assertEqual(evidence.global_competition_roles, frozenset())
        self.assertEqual(len(s.executed), 0)

    async def test_role_query_is_global_exact_user_and_read_only(self):
        sql = str(global_competition_roles_query(USER_ID).compile(
            dialect=postgresql.dialect(), compile_kwargs={'literal_binds': True}
        ))
        self.assertIn('user_roles.organization_id IS NULL', sql)
        self.assertIn(f"user_roles.user_id = '{USER_ID}'", sql)
        self.assertIn('roles.code IN (', sql)
        self.assertIn('competition_participant', sql)
        self.assertIn('competition_expert', sql)
        self.assertIn('competition_committee', sql)
        self.assertTrue(sql.strip().startswith('SELECT'))
        self.assertNotIn('role_permissions', sql)
        self.assertNotIn('INSERT', sql)

    async def test_role_results_whitelisted_and_distinct(self):
        s = FakeAsyncSession([PARTICIPANT_ROLE, PARTICIPANT_ROLE, 'admin', 'learner_fl', EXPERT_ROLE])
        out = await load_global_competition_role_evidence(
            user=SimpleNamespace(id=USER_ID, is_active=True, is_email_verified=True),
            session=s,
        )
        self.assertEqual(out.global_competition_roles, frozenset({PARTICIPANT_ROLE, EXPERT_ROLE}))
        self.assertEqual(len(s.executed), 1)
        self.assertEqual(out.user_id, USER_ID)

    async def test_query_does_not_assume_membership(self):
        s = FakeAsyncSession([PARTICIPANT_ROLE])
        out = await load_global_competition_role_evidence(
            user=SimpleNamespace(id=USER_ID, is_active=True, is_email_verified=True), session=s
        )
        self.assertEqual(assess_competition_role_scope(global_roles=out, competition_id=CONTEST_ID).state, 'membership_unverified')
