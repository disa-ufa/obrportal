import unittest

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.services import compliance_registry_attempts as service


class ProbeContinues(RuntimeError):
    pass


class ExternalMintrudAttemptGuardTests(
    unittest.IsolatedAsyncioTestCase
):

    async def exercise(
        self,
        *,
        registry,
        status,
        accepted_at=None,
        external_id=None,
        must_deny,
        artifact_kind="internal-export-package",
    ):
        oid = str(uuid4())

        obligation = SimpleNamespace(
            id=oid,
            registry=registry,
            status=status,
            enrollment_id=str(uuid4()),
            accepted_at=accepted_at,
            external_id=external_id,
        )

        session = SimpleNamespace(
            execute=AsyncMock(
                return_value=SimpleNamespace(
                    scalar_one_or_none=lambda: obligation,
                )
            ),
            scalar=AsyncMock(
                side_effect=ProbeContinues(
                    "existing downstream validation reached"
                )
            ),
            flush=AsyncMock(),
        )

        with patch.object(
            service,
            "require_registry_attempt_read_committed",
            new=AsyncMock(),
        ):
            if must_deny:

                with self.assertRaisesRegex(
                    service.RegistrySubmissionAttemptError,
                    "accepted or external registration evidence",
                ):
                    await service.create_registry_submission_attempt(
                        session,
                        obligation_id=oid,
                        snapshot={"synthetic_only": True},
                        generated_by_user_id=str(uuid4()),
                        artifact_kind=artifact_kind,
                    )

                session.scalar.assert_not_awaited()

            else:

                with self.assertRaises(ProbeContinues):

                    await service.create_registry_submission_attempt(
                        session,
                        obligation_id=oid,
                        snapshot={"synthetic_only": True},
                        generated_by_user_id=str(uuid4()),
                        artifact_kind=artifact_kind,
                    )

                session.scalar.assert_awaited_once()

        session.execute.assert_awaited_once()
        session.flush.assert_not_awaited()

    async def test_accepted_internal_attempt_denied(self):
        await self.exercise(
            registry="mintrud",
            status="accepted",
            must_deny=True,
        )

    async def test_accepted_portal_attempt_denied(self):
        await self.exercise(
            registry="mintrud",
            status="accepted",
            artifact_kind="portal-upload-artifact",
            must_deny=True,
        )

    async def test_registration_number_protects_stale_status(self):
        await self.exercise(
            registry="mintrud",
            status="approved",
            external_id="90000000000000000001",
            must_deny=True,
        )

    async def test_accepted_time_protects_stale_status(self):
        await self.exercise(
            registry="mintrud",
            status="ready",
            accepted_at=datetime.now(timezone.utc),
            must_deny=True,
        )

    async def test_approved_without_registration_unchanged(self):
        await self.exercise(
            registry="mintrud",
            status="approved",
            must_deny=False,
        )

    async def test_correction_without_registration_unchanged(self):
        await self.exercise(
            registry="mintrud",
            status="correction_required",
            must_deny=False,
        )

    async def test_frdo_behavior_not_changed_by_new_guard(self):
        await self.exercise(
            registry="frdo",
            status="approved",
            must_deny=False,
        )


if __name__ == "__main__":
    unittest.main()
