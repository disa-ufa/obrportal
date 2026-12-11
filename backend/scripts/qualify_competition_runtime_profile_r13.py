
import asyncio
import hashlib
import importlib
import importlib.abc
import importlib.util
import importlib.machinery
import sys

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import SecretStr

importlib.import_module("app.main")

ws = importlib.import_module(
    "app.services.competition_workspace"
)

reg = importlib.import_module(
    "app.services.competition_registration"
)

policy = importlib.import_module(
    "app.services.competition_runtime_profile"
)

ws_api = importlib.import_module(
    "app.api.v1.competition_workspace"
)

config_module = importlib.import_module(
    "app.core.config"
)

router_module = importlib.import_module(
    "app.api.v1.router"
)

assert (
    config_module.settings
    .competition_workspace_operational_enabled
    is False
)

print("OPERATIONAL_SETTING_DEFAULT_OFF=PASS")

LOCAL = "full-local-v1"
OPERATIONAL = "full-operational-v1"

passed = []

def check(label, condition):
    if not condition:
        raise RuntimeError("TEST_FAILED:" + label)

    passed.append(label)
    print(label + "=PASS")

def settings_fixture(**changes):
    values = {
        "competition_workspace_enabled": True,
        "competition_workspace_operational_enabled": True,
        "competition_workspace_marker":
            SecretStr("isolated-fixture-marker"),
        "environment": "production",
        "public_base_url": "https://portal.rcdo02.ru",
    }

    values.update(changes)

    return SimpleNamespace(**values)

def test_profile_selection():
    cases = [
        ("OPERATIONAL_HTTPS_ALLOWED", {}, OPERATIONAL),

        (
            "LOCAL_PROFILE_PRESERVED",
            {
                "environment": "local",
                "public_base_url": "http://127.0.0.1:18082",
                "competition_workspace_operational_enabled": False,
            },
            LOCAL,
        ),

        (
            "OPERATIONAL_FLAG_REQUIRED",
            {"competition_workspace_operational_enabled": False},
            None,
        ),

        (
            "WORKSPACE_SWITCH_REQUIRED",
            {"competition_workspace_enabled": False},
            None,
        ),

        (
            "OPERATIONAL_HTTP_REJECTED",
            {"public_base_url": "http://portal.rcdo02.ru"},
            None,
        ),

        (
            "FOREIGN_DOMAIN_REJECTED",
            {"public_base_url": "https://example.com"},
            None,
        ),

        (
            "FOREIGN_PORT_REJECTED",
            {"public_base_url": "https://portal.rcdo02.ru:8443"},
            None,
        ),

        (
            "LOCAL_ENVIRONMENT_NOT_OPERATIONAL",
            {"environment": "local"},
            None,
        ),

        (
            "USERINFO_URL_REJECTED",
            {
                "public_base_url":
                    "https://fixture@portal.rcdo02.ru"
            },
            None,
        ),

        (
            "INVALID_URL_REJECTED",
            {"public_base_url": "https://[invalid"},
            None,
        ),
    ]

    for name, changes, expected in cases:
        check(
            name,
            policy.configured_profile(
                settings_fixture(**changes)
            ) == expected
        )

    check(
        "LOCAL_SYNTHETIC_MODE_MATCHES",
        policy.workspace_matches_profile(LOCAL, True)
    )

    check(
        "OPERATIONAL_REAL_MODE_MATCHES",
        policy.workspace_matches_profile(OPERATIONAL, False)
    )

    check(
        "LOCAL_PROFILE_REJECTS_REAL_MODE",
        not policy.workspace_matches_profile(LOCAL, False)
    )

    check(
        "OPERATIONAL_PROFILE_REJECTS_SYNTHETIC_MODE",
        not policy.workspace_matches_profile(OPERATIONAL, True)
    )

    check(
        "INVALID_WORKSPACE_MODE_REJECTED",
        not policy.workspace_matches_profile(OPERATIONAL, None)
    )

async def test_runtime_contract():
    settings = settings_fixture()

    marker_hash = hashlib.sha256(
        b"isolated-fixture-marker"
    ).hexdigest()

    fixture = {
        "profile": OPERATIONAL,
        "marker_sha256": marker_hash,
        "database_matches": True,
    }

    cases = [
        ("OPERATIONAL_CONTRACT_VALID", {}, OPERATIONAL),
        ("WRONG_DB_REJECTED", {"database_matches": False}, None),
        ("WRONG_MARKER_REJECTED", {"marker_sha256": "0"*64}, None),
        ("WRONG_PROFILE_REJECTED", {"profile": LOCAL}, None),
        ("INVALID_MARKER_REJECTED", {"marker_sha256": None}, None),
    ]

    for name, changes, expected in cases:
        row = dict(fixture, **changes)

        with patch.object(
            ws, "settings", settings
        ), patch.object(
            ws, "rows",
            new=AsyncMock(return_value=[row])
        ):
            actual = await ws.runtime_profile(None)

        check(name, actual == expected)

    with patch.object(
        ws, "settings", settings
    ), patch.object(
        ws, "rows", new=AsyncMock(return_value=[])
    ):
        check(
            "MISSING_RUNTIME_CONTRACT_REJECTED",
            await ws.runtime_profile(None) is None
        )

    missing_marker = settings_fixture(
        competition_workspace_marker=None
    )

    with patch.object(
        ws, "settings", missing_marker
    ), patch.object(
        ws, "rows", new=AsyncMock()
    ) as query:
        check(
            "MISSING_MARKER_REJECTED",
            await ws.runtime_profile(None) is None
            and query.await_count == 0
        )

    local_settings = settings_fixture(
        environment="local",
        public_base_url="http://127.0.0.1:18082",
        competition_workspace_operational_enabled=False,
    )

    local_row = dict(fixture, profile=LOCAL)

    with patch.object(
        ws, "settings", local_settings
    ), patch.object(
        ws, "rows", new=AsyncMock(return_value=[local_row])
    ):
        check(
            "LOCAL_RUNTIME_CONTRACT_PRESERVED",
            await ws.runtime_profile(None) == LOCAL
        )

async def rejected(call, status, detail=None):
    try:
        await call()
    except HTTPException as exc:
        return (
            exc.status_code == status
            and (detail is None or exc.detail == detail)
        )

    return False

class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value

async def test_contexts():
    for profile, synthetic in (
        (LOCAL, True),
        (OPERATIONAL, False),
    ):
        session = SimpleNamespace(execute=AsyncMock())
        fixture = {"id": "fixture", "synthetic": synthetic}

        with patch.object(
            ws, "runtime_profile",
            new=AsyncMock(return_value=profile)
        ), patch.object(
            reg, "one",
            new=AsyncMock(return_value=fixture)
        ):
            result = await reg.registration_context(session)

        check(
            "REGISTRATION_PROFILE_MATCH_" + profile,
            result is fixture
        )

        with patch.object(
            ws, "runtime_profile",
            new=AsyncMock(return_value=profile)
        ), patch.object(
            reg, "one",
            new=AsyncMock(
                return_value=dict(
                    fixture,
                    synthetic=not synthetic
                )
            )
        ):
            check(
                "REGISTRATION_CROSS_MODE_REFUSED_" + profile,
                await rejected(
                    lambda: reg.registration_context(session),
                    503
                )
            )

        for row_mode in (synthetic, not synthetic):
            w = object.__new__(ws.Workspace)

            w.actor_id = "fixture-user"
            w.slug = "distant-teacher"

            w.s = SimpleNamespace(
                execute=AsyncMock(
                    side_effect=[
                        None,
                        None,
                        ScalarResult(SimpleNamespace(id="fixture")),
                        ScalarResult(
                            SimpleNamespace(
                                is_active=True,
                                is_email_verified=True
                            )
                        ),
                    ]
                )
            )

            with patch.object(
                ws, "runtime_profile",
                new=AsyncMock(return_value=profile)
            ), patch.object(
                ws, "rows",
                new=AsyncMock(
                    return_value=[
                        {"synthetic": row_mode, "version": 1}
                    ]
                )
            ):
                if row_mode is synthetic:
                    check(
                        "WORKSPACE_MATCH_" + profile,
                        await w.open(write=True) is w
                    )
                else:
                    check(
                        "WORKSPACE_CROSS_MODE_REFUSED_" + profile,
                        await rejected(
                            lambda: w.open(write=True),
                            409
                        )
                    )

async def test_public_api():
    for profile, synthetic in (
        (LOCAL, True),
        (OPERATIONAL, False),
    ):
        fixture = {
            "slug": "distant-teacher",
            "title": "Fixture",
        }

        with patch.object(
            ws, "runtime_profile",
            new=AsyncMock(return_value=profile)
        ), patch.object(
            ws, "rows",
            new=AsyncMock(return_value=[fixture])
        ) as query:

            result = await ws_api.public_configuration(
                "distant-teacher",
                session=None
            )

            check(
                "PUBLIC_MODE_FILTER_" + profile,
                result["configured"] is True
                and result["synthetic"] is synthetic
                and query.call_args.kwargs["synthetic"]
                    is synthetic
                and "s.synthetic=:synthetic"
                    in query.call_args.args[1]
            )

            caps = await ws_api.capabilities(session=None)

            check(
                "CAPABILITIES_" + profile,
                caps["enabled"] is True
                and caps["profile"] == profile
                and caps["synthetic"] is synthetic
            )

    with patch.object(
        ws, "runtime_profile",
        new=AsyncMock(return_value=OPERATIONAL)
    ):
        check(
            "UNQUALIFIED_PUBLIC_RESULTS_REFUSED",
            await rejected(
                lambda: ws_api.published(
                    "distant-teacher", session=None
                ),
                404
            )
        )

async def test_membership_guard():
    w = object.__new__(ws.Workspace)

    w.config = {"synthetic": False}
    w.c = SimpleNamespace(id="fixture-competition")
    w.slug = "distant-teacher"
    w.actor_id = "fixture-committee"

    w.require = AsyncMock()
    w.replay = AsyncMock(return_value=None)

    w.registration_review_checks = AsyncMock(
        return_value={
            "has_form": False,
            "email_verified": False,
            "documents_verified": False,
            "test_documents": False,
        }
    )

    w.s = SimpleNamespace(
        execute=AsyncMock(
            return_value=ScalarResult(
                SimpleNamespace(
                    is_active=True,
                    is_email_verified=True
                )
            )
        )
    )

    member = {
        "user_id": "fixture-participant",
        "version": 1,
        "state": "pending",
        "role_code": "competition_participant",
    }

    with patch.object(
        ws, "rows",
        new=AsyncMock(return_value=[member])
    ):
        check(
            "OPERATIONAL_APPROVAL_WITHOUT_FORM_REFUSED",
            await rejected(
                lambda: w.decide_membership(
                    "fixture-membership",
                    {
                        "expected_version": 1,
                        "state": "approved",
                    },
                    "fixture-key"
                ),
                409,
                "membership.registration_checks_failed"
            )
            and w.s.execute.await_count == 1
        )

    check(
        "OPERATIONAL_RESULT_CALCULATION_REFUSED",
        await rejected(
            lambda: w.calculate_results(),
            409,
            "competition.operational_results_not_qualified"
        )
    )

    w._runtime_profile = OPERATIONAL

    check(
        "UNQUALIFIED_OPERATIONAL_CREATION_REFUSED",
        await rejected(
            lambda: w.create({}, "fixture-key"),
            409,
            "competition.operational_creation_not_qualified"
        )
    )

def test_router():
    settings = config_module.settings

    scenarios = [
        ("local", "http://127.0.0.1:18082", False, True),
        ("production", "https://portal.rcdo02.ru", False, False),
        ("production", "https://portal.rcdo02.ru", True, True),
        ("production", "http://portal.rcdo02.ru", True, False),
    ]

    for index, (
        environment, url, operational, expected
    ) in enumerate(scenarios, 1):

        with patch.object(
            settings, "environment", environment
        ), patch.object(
            settings, "public_base_url", url
        ), patch.object(
            settings, "competition_workspace_enabled", True
        ), patch.object(
            settings,
            "competition_workspace_operational_enabled",
            operational
        ):
            module = importlib.reload(router_module)

            routes = [
                getattr(route, "path", "")
                for route in module.api_router.routes
            ]

            found = any(
                p.endswith("/competition-workspace/capabilities")
                for p in routes
            )

            check(
                "ROUTER_SCENARIO_" + str(index),
                found is expected
            )

async def main():
    test_profile_selection()
    await test_runtime_contract()
    await test_contexts()
    await test_public_api()
    await test_membership_guard()

asyncio.run(main())

test_router()

assert len(passed) == 43, len(passed)

print("SECURITY_PROFILE_TESTS=43/43 PASS")
print("OFFLINE_QUALIFICATION=PASS")


import importlib
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock, patch

from fastapi import HTTPException

Competition = importlib.import_module(
    "app.models.competition"
).Competition

assert not hasattr(Competition, "active_rules_revision_id")
assert not hasattr(
    Competition,
    "active_registration_consent_revision_id"
)

print("ACTUAL_ORM_MODEL_CONTRACT=CONFIRMED")

async def opening_test(label, row_present, rules_present, docs_present):
    now = datetime.now(timezone.utc)

    fields = {
        "title": "Isolated fixture",
        "timezone": "Asia/Yekaterinburg",
        "applications_open_at": now - timedelta(days=1),
        "applications_close_at": now + timedelta(days=1),
    }

    # Actual installed SQLAlchemy model, not an extended fake object.
    competition = Competition(
        id="fixture-competition",
        slug="distant-teacher",
        status="draft",
        active_consent_revision_id="fixture-material-consent",
        **fields,
    )

    w = object.__new__(ws.Workspace)

    w.c = competition
    w.config = {
        "synthetic": False,
        "version": 1,
        "published_results": None,
    }

    w.require = AsyncMock()
    w.replay = AsyncMock(return_value=None)
    w.revision = AsyncMock(return_value=(object(), now))
    w.view_config = Mock(return_value={})
    w.event = AsyncMock(return_value={"configured": True})

    w.s = SimpleNamespace(
        execute=AsyncMock(),
        flush=AsyncMock(),
    )

    row = {
        "id": competition.id,
        "active_rules_revision_id": "fixture-rules",
        "active_registration_consent_revision_id":
            "fixture-registration-consent",
    } if row_present else None

    rules = object() if rules_present else None
    docs = object() if docs_present else None

    expected = row_present and rules_present and docs_present

    with patch.object(
        ws, "validate_configuration", return_value=fields
    ), patch.object(
        reg, "one", new=AsyncMock(return_value=row)
    ) as query, patch.object(
        reg, "current_rules",
        new=AsyncMock(return_value=rules)
    ) as rules_query, patch.object(
        reg, "current_documents",
        new=AsyncMock(return_value=docs)
    ) as docs_query:

        try:
            result = await w.configure(
                {
                    "status": "registration",
                    "expected_version": 1,
                },
                "fixture-key-0001",
            )
        except HTTPException as exc:
            assert not expected
            assert exc.status_code == 409
            assert exc.detail == (
                "competition.registration_documents_unavailable"
            )
            assert w.s.flush.await_count == 0
            assert w.event.await_count == 0
            assert competition.status == "draft"
            assert w.config["version"] == 1
        else:
            assert expected
            assert result == {"configured": True}
            assert competition.status == "registration"
            assert w.config["version"] == 2
            assert w.event.await_count == 1

        assert query.await_count == 1
        assert query.call_args.kwargs["cid"] == competition.id

        sql = query.call_args.args[1]

        assert "active_rules_revision_id" in sql
        assert "active_registration_consent_revision_id" in sql
        assert "WHERE id=:cid" in sql

        assert rules_query.await_count == int(row_present)
        assert docs_query.await_count == int(
            row_present and rules_present
        )

        if row_present:
            config = rules_query.call_args.args[1]
            assert config["synthetic"] is False
            assert config["id"] == competition.id
            assert config["active_rules_revision_id"] == "fixture-rules"

        if row_present and rules_present:
            assert docs_query.call_args.args[2] is rules

    print(label + "=PASS")

async def additional_tests():
    await opening_test(
        "ACTUAL_ORM_VALID_DOCUMENT_PAIR",
        True, True, True
    )

    await opening_test(
        "ACTUAL_ORM_MISSING_COMPETITION_REFUSED",
        False, False, False
    )

    await opening_test(
        "ACTUAL_ORM_MISSING_RULES_REFUSED",
        True, False, False
    )

    await opening_test(
        "ACTUAL_ORM_MISSING_CONSENT_REFUSED",
        True, True, False
    )

asyncio.run(additional_tests())

print("ACTUAL_ORM_WORKFLOW_TESTS=4/4 PASS")
print("CUMULATIVE_STAGE_TESTS=47/47 PASS")