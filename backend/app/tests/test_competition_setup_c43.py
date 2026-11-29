import unittest

from types import SimpleNamespace
from unittest.mock import AsyncMock

from sqlalchemy.dialects import postgresql

from app.services import competition_setup_c43 as setup


class CompetitionSetupTests(
    unittest.IsolatedAsyncioTestCase
):
    def setUp(self):
        self.session = SimpleNamespace(
            execute=AsyncMock(),
            commit=AsyncMock(),
            rollback=AsyncMock(),
        )

    def scalar(self, value):
        return SimpleNamespace(
            scalar_one_or_none=lambda: value
        )

    def mapping(self, row):
        return SimpleNamespace(
            mappings=lambda: SimpleNamespace(
                one_or_none=lambda: row
            )
        )

    def existing(self, **changes):
        return {
            "id": "existing-competition",
            **setup.initial_values(),
            **changes,
        }

    def test_initial_state_is_closed(self):
        values = setup.initial_values()

        self.assertEqual(
            values["slug"], "distant-teacher"
        )
        self.assertEqual(values["status"], "draft")
        self.assertEqual(
            values["timezone"], "Asia/Yekaterinburg"
        )
        self.assertIsNone(
            values["applications_open_at"]
        )
        self.assertIsNone(
            values["applications_close_at"]
        )
        self.assertIsNone(
            values["active_consent_revision_id"]
        )

    def test_create_sql_is_idempotent(self):
        statement = setup.build_create_statement(
            "test-competition"
        )

        sql = str(statement.compile(
            dialect=postgresql.dialect()
        )).lower()

        self.assertIn("insert into competitions", sql)
        self.assertIn(
            "on conflict (slug) do nothing", sql
        )
        self.assertIn("returning competitions.id", sql)
        self.assertNotIn("do update", sql)

    async def test_creation_writes_audit(self):
        self.session.execute.side_effect = [
            self.scalar("created-competition"),
            None,
        ]

        result = await setup.initialize_distant_teacher(
            self.session
        )

        self.assertTrue(result["created"])
        self.assertEqual(result["status"], "draft")
        self.assertEqual(
            result["id"], "created-competition"
        )

        self.assertEqual(
            self.session.execute.await_count, 2
        )

        audit = (
            self.session.execute.call_args_list[1]
            .args[0]
            .compile(dialect=postgresql.dialect())
        )

        self.assertEqual(
            audit.params["action"],
            "competition.initialized",
        )
        self.assertEqual(
            audit.params["entity_id"],
            "created-competition",
        )
        self.assertIsNone(
            audit.params["actor_user_id"]
        )
        self.assertFalse(
            audit.params["payload"]["registration_open"]
        )

        self.session.commit.assert_not_awaited()

    async def test_repeated_bootstrap_is_read_only(self):
        self.session.execute.side_effect = [
            self.scalar(None),
            self.mapping(self.existing()),
        ]

        result = await setup.initialize_distant_teacher(
            self.session
        )

        self.assertFalse(result["created"])
        self.assertEqual(
            result["id"], "existing-competition"
        )
        self.assertEqual(
            self.session.execute.await_count, 2
        )

        sql = str(
            self.session.execute.call_args_list[1].args[0]
        ).lower()

        self.assertIn("for update", sql)
        self.session.commit.assert_not_awaited()

    async def test_existing_open_contest_is_preserved(self):
        self.session.execute.side_effect = [
            self.scalar(None),
            self.mapping(
                self.existing(status="registration")
            ),
        ]

        with self.assertRaises(
            setup.CompetitionSetupConflict
        ):
            await setup.initialize_distant_teacher(
                self.session
            )

        self.assertEqual(
            self.session.execute.await_count, 2
        )
        self.session.commit.assert_not_awaited()

    async def test_existing_settings_are_preserved(self):
        self.session.execute.side_effect = [
            self.scalar(None),
            self.mapping(
                self.existing(timezone="UTC")
            ),
        ]

        with self.assertRaises(
            setup.CompetitionSetupConflict
        ):
            await setup.initialize_distant_teacher(
                self.session
            )

        self.session.commit.assert_not_awaited()

    async def test_missing_existing_row_fails_closed(self):
        self.session.execute.side_effect = [
            self.scalar(None),
            self.mapping(None),
        ]

        with self.assertRaises(
            setup.CompetitionSetupConflict
        ):
            await setup.initialize_distant_teacher(
                self.session
            )

        self.session.commit.assert_not_awaited()

    async def test_audit_failure_propagates(self):
        self.session.execute.side_effect = [
            self.scalar("created-competition"),
            RuntimeError("synthetic audit failure"),
        ]

        with self.assertRaisesRegex(
            RuntimeError, "synthetic audit failure"
        ):
            await setup.initialize_distant_teacher(
                self.session
            )

        self.session.commit.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
