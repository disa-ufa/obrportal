"""C4.1D pure read-model tests: no DB, HTTP, Docker or external services."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from app.services.competition_entry_read_model import (
    CompetitionEntryFacts, assess_competition_entry,
)

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)


def ready(**changes):
    data = dict(
        authenticated=True, account_active=True, email_verified=True,
        admission_verified=True, competition_status="registration", applications_enabled=True,
        applications_open_at=NOW - timedelta(days=1),
        applications_close_at=NOW + timedelta(days=1), evaluated_at=NOW,
    )
    data.update(changes)
    return CompetitionEntryFacts(**data)


class CompetitionEntryReadModelTests(unittest.TestCase):
    def assert_read_only(self, decision):
        self.assertFalse(decision.can_start_application)
        self.assertFalse(decision.can_update_draft)
        self.assertFalse(decision.can_upload_materials)
        self.assertFalse(decision.can_submit_application)

    def test_open_eligible_remains_fail_closed(self):
        d = assess_competition_entry(ready())
        self.assertEqual(d.state, "eligible_read_only")
        self.assertTrue(d.registration_open)
        self.assertFalse(d.can_view_own_application)
        self.assert_read_only(d)

    def test_anonymous_wins_over_forged_claims(self):
        d = assess_competition_entry(ready(authenticated=False, admission_verified=True))
        self.assertEqual(d.state, "sign_in_required")
        self.assert_read_only(d)

    def test_truthy_string_not_authentication(self):
        d = assess_competition_entry(ready(authenticated="true"))
        self.assertEqual(d.state, "sign_in_required")

    def test_inactive_user_denied(self):
        self.assertEqual(assess_competition_entry(ready(account_active=False)).state, "account_inactive")

    def test_unverified_email_denied(self):
        self.assertEqual(assess_competition_entry(ready(email_verified=False)).state, "email_verification_required")

    def test_unknown_membership_denied(self):
        self.assertEqual(assess_competition_entry(ready(admission_verified=None)).state, "admission_not_verified")

    def test_false_membership_denied(self):
        self.assertEqual(assess_competition_entry(ready(admission_verified=False)).state, "admission_not_verified")

    def test_truthy_string_is_not_membership(self):
        self.assertEqual(assess_competition_entry(ready(admission_verified="true")).state, "admission_not_verified")

    def test_unconfigured_competition_denied(self):
        self.assertEqual(assess_competition_entry(ready(competition_status=None)).state, "competition_unconfigured")

    def test_review_open_and_final_closed(self):
        self.assertEqual(assess_competition_entry(ready(competition_status="review")).state, "eligible_read_only")
        self.assertEqual(assess_competition_entry(ready(competition_status="final")).state, "registration_closed")
        self.assertEqual(assess_competition_entry(ready(applications_enabled=False)).state, "registration_closed")

    def test_missing_window_denied(self):
        self.assertEqual(assess_competition_entry(ready(applications_close_at=None)).state, "registration_closed")

    def test_naive_time_denied(self):
        self.assertEqual(assess_competition_entry(ready(evaluated_at=NOW.replace(tzinfo=None))).state, "registration_closed")

    def test_close_is_exclusive(self):
        self.assertEqual(assess_competition_entry(ready(applications_close_at=NOW)).state, "registration_closed")

    def test_open_is_inclusive(self):
        self.assertEqual(assess_competition_entry(ready(applications_open_at=NOW)).state, "eligible_read_only")

    def test_before_open_denied(self):
        self.assertEqual(assess_competition_entry(ready(applications_open_at=NOW + timedelta(seconds=1))).state, "registration_closed")

    def test_owned_draft_shown_read_only(self):
        d = assess_competition_entry(ready(owned_application_verified=True, application_status="draft"))
        self.assertEqual(d.state, "existing_application_read_only")
        self.assertEqual(d.own_application_status, "draft")
        self.assertTrue(d.can_view_own_application)
        self.assert_read_only(d)

    def test_owned_submitted_visible_even_when_closed(self):
        d = assess_competition_entry(ready(competition_status="review", applications_enabled=False, owned_application_verified=True, application_status="submitted"))
        self.assertEqual(d.own_application_status, "submitted")
        self.assertFalse(d.registration_open)
        self.assert_read_only(d)

    def test_unowned_application_never_leaks_status(self):
        d = assess_competition_entry(ready(application_status="submitted", owned_application_verified=False))
        self.assertEqual(d.state, "ownership_unverified")
        self.assertIsNone(d.own_application_status)
        self.assertFalse(d.can_view_own_application)

    def test_unknown_owned_state_denied(self):
        d = assess_competition_entry(ready(application_status="invented", owned_application_verified=True))
        self.assertEqual(d.state, "data_inconsistent")
        self.assertIsNone(d.own_application_status)

    def test_owned_flag_without_application_denied(self):
        d = assess_competition_entry(ready(application_status=None, owned_application_verified=True))
        self.assertEqual(d.state, "data_inconsistent")

    def test_existing_owned_draft_remains_readable_without_admission(self):
        d = assess_competition_entry(ready(admission_verified=False, owned_application_verified=True, application_status="draft"))
        self.assertTrue(d.can_view_own_application)
        self.assert_read_only(d)

    def test_invalid_order_of_time_window_denied(self):
        d = assess_competition_entry(ready(applications_open_at=NOW + timedelta(days=1), applications_close_at=NOW-timedelta(days=1)))
        self.assertEqual(d.state, "registration_closed")

    def test_all_existing_statuses_read_only(self):
        for status in ("draft", "submitted", "under_review", "correction_requested", "admitted", "rejected", "withdrawn"):
            with self.subTest(status=status):
                d = assess_competition_entry(ready(application_status=status, owned_application_verified=True))
                self.assertEqual(d.own_application_status, status)
                self.assert_read_only(d)


if __name__ == "__main__":
    unittest.main()
