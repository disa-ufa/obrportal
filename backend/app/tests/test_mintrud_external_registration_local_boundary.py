import unittest
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

from app.services.mintrud_external_registration_local_boundary import (
    ExternalRegistrationBoundaryError,
    validate_local_trial_target,
    normalize_trial_scope,
    validate_synthetic_membership,
    _deny_commit,
)


def uid(n):
    return str(UUID(int=n))


def target():
    return (
        SimpleNamespace(
            environment="local",
            production_exports_enabled=False,
            local_mintrud_xml_export_enabled=True,
            local_mintrud_db_marker=object(),
        ),
        SimpleNamespace(
            drivername="postgresql+asyncpg",
            host="obr-m4p9-20261111-pg",
            port=5432,
            database="obrportal_m4p9_workspace_20261111",
            username="obrportal_m4p9_login",
            query={},
        ),
    )


def members():
    rows = []

    for i in range(1, 76):
        rows.append({
            "member_id": uid(1000 + i),
            "enrollment_id": uid(2000 + i),
            "obligation_id": uid(3000 + i),
            "obligation_enrollment_id": uid(2000 + i),
            "protocol_course_id": uid(1),
            "enrollment_course_id": uid(1),
            "learner_email": f"synthetic-{i}@example.invalid",
            "registry": "mintrud",
            "enrollment_status": "completed",
            "knowledge_check_result": "satisfactory",
        })

    return rows


class LocalBoundaryTests(unittest.TestCase):

    def test_exact_local_target(self):
        settings, url = target()

        validate_local_trial_target(
            settings=settings,
            url=url,
        )

    def test_production_environment_denied(self):
        settings, url = target()
        settings.environment = "production"

        with self.assertRaises(ExternalRegistrationBoundaryError):
            validate_local_trial_target(
                settings=settings,
                url=url,
            )

    def test_production_exports_denied(self):
        settings, url = target()
        settings.production_exports_enabled = True

        with self.assertRaises(ExternalRegistrationBoundaryError):
            validate_local_trial_target(
                settings=settings,
                url=url,
            )

    def test_wrong_target_components_denied(self):
        for key, value in (
            ("host", "production-postgres"),
            ("database", "production"),
            ("username", "postgres"),
            ("port", 5433),
            ("drivername", "sqlite"),
            ("query", {"host": "other-host"}),
        ):
            with self.subTest(key=key):
                settings, url = target()
                setattr(url, key, value)

                with self.assertRaises(
                    ExternalRegistrationBoundaryError
                ):
                    validate_local_trial_target(
                        settings=settings,
                        url=url,
                    )

    def test_missing_marker_denied(self):
        settings, url = target()
        settings.local_mintrud_db_marker = None

        with self.assertRaises(ExternalRegistrationBoundaryError):
            validate_local_trial_target(
                settings=settings,
                url=url,
            )

    def test_scope_order_and_duplicate_guard(self):
        payload = {
            "actor_id": uid(1),
            "protocol_id": uid(2),
            "obligation_ids": [uid(4), uid(3)],
            "expected_snapshot_sha256": "a" * 64,
        }

        result = normalize_trial_scope(**payload)

        self.assertEqual(
            result,
            (uid(3), uid(4)),
        )

        payload["obligation_ids"] = [uid(3), uid(3)]

        with self.assertRaises(ExternalRegistrationBoundaryError):
            normalize_trial_scope(**payload)

    def test_all_75_synthetic_members(self):
        rows = members()
        before = deepcopy(rows)

        result = validate_synthetic_membership(
            course_slug="sync6d-synthetic-case",
            rows=rows,
            expected_ids=[
                row["obligation_id"] for row in rows
            ],
        )

        self.assertEqual(result, 75)
        self.assertEqual(rows, before)

    def test_real_or_incomplete_membership_denied(self):
        for phase in (
            "real_course",
            "real_learner",
            "missing",
            "wrong_registry",
            "wrong_course",
            "wrong_enrollment",
        ):
            with self.subTest(phase=phase):
                rows = members()
                ids = [
                    row["obligation_id"] for row in rows
                ]
                slug = "sync6d-synthetic-case"

                if phase == "real_course":
                    slug = "first-aid"

                elif phase == "real_learner":
                    rows[-1]["learner_email"] = "learner@example.org"

                elif phase == "missing":
                    rows.pop()

                elif phase == "wrong_registry":
                    rows[-1]["registry"] = "frdo"

                elif phase == "wrong_course":
                    rows[-1]["enrollment_course_id"] = uid(99)

                elif phase == "wrong_enrollment":
                    rows[-1]["obligation_enrollment_id"] = uid(99)

                with self.assertRaises(
                    ExternalRegistrationBoundaryError
                ):
                    validate_synthetic_membership(
                        course_slug=slug,
                        rows=rows,
                        expected_ids=ids,
                    )

    def test_commit_listener_denies(self):
        with self.assertRaisesRegex(
            ExternalRegistrationBoundaryError,
            "commit_forbidden",
        ):
            _deny_commit(None)


if __name__ == "__main__":
    unittest.main()
