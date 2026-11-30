"""C4.1F read-only contract tests. No database, network or filesystem writes."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from sqlalchemy.dialects import postgresql

from app.services.competition_membership_read_c41f import (
    competition_memberships_query,
    load_verified_membership_proof,
)
from app.services.competition_role_scope_c41e import (
    PARTICIPANT_ROLE, EXPERT_ROLE, COMMITTEE_ROLE,
    GlobalRoleEvidence, assess_competition_role_scope,
)

USER = 'user-c41f-uuid'
CONTEST = 'competition-2027-id'
REVIEWER = 'different-reviewer-id'
WHEN = datetime(2026, 11, 22, 0, 0, tzinfo=timezone.utc)
NOW = datetime(2026, 11, 23, 0, 0, tzinfo=timezone.utc)


def identity(**kw):
    d = dict(id=USER, is_active=True, is_email_verified=True)
    d.update(kw)
    return SimpleNamespace(**d)


def row(**kw):
    d = dict(competition_id=CONTEST, user_id=USER, role_code=PARTICIPANT_ROLE,
             state='approved', verified_by_user_id=REVIEWER, verified_at=WHEN,
             revoked_at=None)
    d.update(kw)
    return tuple(d[key] for key in (
        'competition_id', 'user_id', 'role_code', 'state', 'verified_by_user_id',
        'verified_at', 'revoked_at'))


class StubResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeSession:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.executed = []

    async def execute(self, query):
        self.executed.append(query)
        return StubResult(self.rows)


class QueryTests(unittest.TestCase):
    def test_compiles_to_exact_scoped_select(self):
        sql = str(competition_memberships_query(
            user_id=USER, competition_id=CONTEST,
        ).compile(dialect=postgresql.dialect(), compile_kwargs={'literal_binds': True}))
        self.assertTrue(sql.lstrip().startswith('SELECT '))
        self.assertIn('FROM competition_memberships', sql)
        self.assertIn("competition_memberships.user_id = 'user-c41f-uuid'", sql)
        self.assertIn("competition_memberships.competition_id = 'competition-2027-id'", sql)
        self.assertIn("competition_memberships.state = 'approved'", sql)
        for word in ('INSERT ', 'UPDATE ', 'DELETE ', 'CREATE ', 'DROP '):
            self.assertNotIn(word, sql.upper())


class MembershipReadTests(unittest.IsolatedAsyncioTestCase):
    async def read(self, rows, *, user=None, contest=CONTEST, now=NOW):
        s = FakeSession(rows)
        proof = await load_verified_membership_proof(
            user=identity() if user is None else user,
            competition_id=contest, session=s, evaluated_at=now,
        )
        return proof, s

    async def test_valid_approved_participant(self):
        proof, session = await self.read([row()])
        self.assertTrue(proof.verified)
        self.assertEqual(proof.user_id, USER)
        self.assertEqual(proof.competition_id, CONTEST)
        self.assertEqual(proof.verified_role_codes, frozenset({PARTICIPANT_ROLE}))
        self.assertEqual(len(session.executed), 1)

    async def test_multiple_roles_read_only(self):
        proof, session = await self.read([row(), row(role_code=EXPERT_ROLE)])
        self.assertEqual(proof.verified_role_codes, frozenset({PARTICIPANT_ROLE, EXPERT_ROLE}))
        d = assess_competition_role_scope(
            global_roles=GlobalRoleEvidence(USER, True, True,
                                            frozenset({PARTICIPANT_ROLE, EXPERT_ROLE})),
            competition_id=CONTEST, membership=proof,
        )
        self.assertEqual(d.state, 'roles_confirmed_read_only')
        self.assertEqual(d.confirmed_role_codes, (EXPERT_ROLE, PARTICIPANT_ROLE))
        self.assertFalse(d.can_create_application)
        self.assertFalse(d.can_submit_application)
        self.assertFalse(d.can_assess_submission)
        self.assertFalse(d.can_manage_competition)

    async def test_no_rows_fail_closed(self):
        proof, s = await self.read([])
        self.assertIsNone(proof)
        self.assertEqual(len(s.executed), 1)

    async def test_anonymous_skips_query(self):
        s = FakeSession([row()])
        self.assertIsNone(await load_verified_membership_proof(
            user=None, competition_id=CONTEST, session=s, evaluated_at=NOW))
        self.assertEqual(s.executed, [])

    async def test_unverified_skips_query(self):
        proof, s = await self.read([row()], user=identity(is_email_verified=False))
        self.assertIsNone(proof)
        self.assertEqual(s.executed, [])

    async def test_inactive_skips_query(self):
        proof, s = await self.read([row()], user=identity(is_active=False))
        self.assertIsNone(proof)
        self.assertEqual(s.executed, [])

    async def test_truthy_account_flags_denied(self):
        for updates in ({'is_active':'true'}, {'is_email_verified':1}):
            proof, s = await self.read([row()], user=identity(**updates))
            self.assertIsNone(proof)
            self.assertEqual(s.executed, [])

    async def test_invalid_user_id_skips_query(self):
        for uid in ('', ' user', 'u\nser', None):
            proof, s = await self.read([row()], user=identity(id=uid))
            self.assertIsNone(proof)
            self.assertEqual(s.executed, [])

    async def test_invalid_contest_id_skips_query(self):
        for cid in ('', ' competition ', 'competition\n2027', None, 'a'*129):
            proof, s = await self.read([row()], contest=cid)
            self.assertIsNone(proof)
            self.assertEqual(s.executed, [])

    async def test_foreign_user_row_denied(self):
        self.assertIsNone((await self.read([row(user_id='other-user')]))[0])

    async def test_foreign_competition_row_denied(self):
        self.assertIsNone((await self.read([row(competition_id='contest-2026')]))[0])

    async def test_pending_denied(self):
        self.assertIsNone((await self.read([row(state='pending')]))[0])

    async def test_revoked_denied(self):
        self.assertIsNone((await self.read([row(revoked_at=NOW)]))[0])

    async def test_bad_verifier_denied(self):
        for verifier in (None, '', ' admin ', USER, 123):
            self.assertIsNone((await self.read([row(verified_by_user_id=verifier)]))[0])

    async def test_missing_timestamp_denied(self):
        self.assertIsNone((await self.read([row(verified_at=None)]))[0])

    async def test_naive_timestamp_denied(self):
        self.assertIsNone((await self.read([row(verified_at=WHEN.replace(tzinfo=None))]))[0])

    async def test_future_timestamp_denied(self):
        self.assertIsNone((await self.read([row(verified_at=NOW+timedelta(seconds=1))]))[0])

    async def test_invalid_now_denied_before_query(self):
        proof, s = await self.read([row()], now=NOW.replace(tzinfo=None))
        self.assertIsNone(proof)
        self.assertEqual(s.executed, [])

    async def test_unknown_role_denied(self):
        for role in ('learner_fl','admin','competition_admin','',None):
            self.assertIsNone((await self.read([row(role_code=role)]))[0])

    async def test_duplicate_role_rows_denied(self):
        self.assertIsNone((await self.read([row(),row()]))[0])

    async def test_invalid_one_of_two_denies_all(self):
        self.assertIsNone((await self.read([row(),row(role_code=EXPERT_ROLE, verified_by_user_id='')]))[0])

    async def test_malformed_row_denied(self):
        self.assertIsNone((await self.read([('only one value',)]))[0])

    async def test_no_global_role_does_not_grant(self):
        proof, _ = await self.read([row()])
        d = assess_competition_role_scope(
            global_roles=GlobalRoleEvidence(USER, True, True, frozenset({'learner_fl'})),
            competition_id=CONTEST, membership=proof,
        )
        self.assertEqual(d.state, 'no_competition_role')

    async def test_global_role_other_contest_denied(self):
        proof, _ = await self.read([row()])
        d = assess_competition_role_scope(
            global_roles=GlobalRoleEvidence(USER, True, True, frozenset({PARTICIPANT_ROLE})),
            competition_id='another-contest', membership=proof,
        )
        self.assertEqual(d.state, 'membership_unverified')

    async def test_approved_committee_still_no_write(self):
        proof, _ = await self.read([row(role_code=COMMITTEE_ROLE)])
        d = assess_competition_role_scope(
            global_roles=GlobalRoleEvidence(USER, True, True, frozenset({COMMITTEE_ROLE})),
            competition_id=CONTEST, membership=proof,
        )
        self.assertEqual(d.state, 'roles_confirmed_read_only')
        self.assertFalse(d.can_manage_competition)


if __name__ == '__main__':
    unittest.main()
