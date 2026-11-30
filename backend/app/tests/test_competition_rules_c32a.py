import unittest

from app.services.competition_application_rules import (
    CompetitionValidationError,
    assert_can_edit_draft,
    assert_can_submit,
    normalize_draft_payload,
)


def valid_submission(**overrides):
    data = {
        "status": "draft",
        "full_name": "Иванов Иван Иванович",
        "email": "teacher@example.org",
        "account_active": True,
        "email_verified": True,
        "position": "Учитель",
        "organization_name": "Образовательная организация",
        "municipality": "Городской округ",
        "consent_verified": True,
        "registration_open": True,
    }
    data.update(overrides)
    return data


class CompetitionApplicationRulesTests(unittest.TestCase):

    def test_partial_draft_is_allowed(self):
        result = normalize_draft_payload({
            "position": " Учитель ",
        })
        self.assertEqual(result, {"position": "Учитель"})

    def test_whitespace_is_normalized(self):
        result = normalize_draft_payload({
            "organization_name": "  Школа   номер 1 ",
        })
        self.assertEqual(
            result["organization_name"],
            "Школа номер 1",
        )

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(CompetitionValidationError):
            normalize_draft_payload({
                "user_id": "another-user",
            })

    def test_oversized_field_is_rejected(self):
        with self.assertRaises(CompetitionValidationError):
            normalize_draft_payload({
                "position": "x" * 256,
            })

    def test_submitted_application_cannot_be_edited(self):
        with self.assertRaises(CompetitionValidationError):
            assert_can_edit_draft("submitted")

    def test_draft_can_be_edited(self):
        assert_can_edit_draft("draft")

    def test_unverified_email_blocks_submission(self):
        with self.assertRaises(CompetitionValidationError):
            assert_can_submit(**valid_submission(
                email_verified=False,
            ))

    def test_missing_consent_blocks_submission(self):
        with self.assertRaises(CompetitionValidationError):
            assert_can_submit(**valid_submission(
                consent_verified=False,
            ))

    def test_closed_registration_blocks_submission(self):
        with self.assertRaises(CompetitionValidationError):
            assert_can_submit(**valid_submission(
                registration_open=False,
            ))

    def test_missing_organization_blocks_submission(self):
        with self.assertRaises(CompetitionValidationError):
            assert_can_submit(**valid_submission(
                organization_name=None,
            ))

    def test_inactive_account_blocks_submission(self):
        with self.assertRaises(CompetitionValidationError):
            assert_can_submit(**valid_submission(
                account_active=False,
            ))

    def test_successful_submission_snapshot(self):
        result = assert_can_submit(
            **valid_submission()
        )
        self.assertEqual(
            result["full_name_snapshot"],
            "Иванов Иван Иванович",
        )
        self.assertEqual(
            result["position"],
            "Учитель",
        )


if __name__ == "__main__":
    unittest.main()
