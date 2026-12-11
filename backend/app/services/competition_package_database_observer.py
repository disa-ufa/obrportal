"""Trusted internal PostgreSQL publication observer.

Uses the accepted reconciliation implementation without
duplicating its business queries.

No default database configuration, application session reuse,
HTTP entry point, writer invocation, automatic retry or commit.
"""

import asyncio
from copy import deepcopy
import re

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.services.competition_package_reconciliation import (
    inspect_record,
)


class PublicationObserverError(RuntimeError):
    """Sanitized failure, never an absent/conflict observation."""


def require(condition, code):
    if not condition:
        raise PublicationObserverError(code)


def validate_configuration(
    database_url,
    expected_database,
    expected_user,
    lock_timeout_ms,
):
    require(
        isinstance(database_url, URL),
        "observer.invalid_database_url",
    )

    require(
        database_url.drivername == "postgresql+asyncpg",
        "observer.invalid_database_driver",
    )

    require(
        isinstance(expected_database, str)
        and bool(expected_database.strip())
        and isinstance(expected_user, str)
        and bool(expected_user.strip()),
        "observer.invalid_expected_identity",
    )

    require(
        database_url.database == expected_database
        and database_url.username == expected_user,
        "observer.configuration_identity_mismatch",
    )

    require(
        isinstance(database_url.host, str)
        and bool(database_url.host.strip())
        and type(database_url.port) is int
        and 1 <= database_url.port <= 65535
        and database_url.password is not None
        and bool(str(database_url.password)),
        "observer.explicit_connection_required",
    )

    require(
        not database_url.query,
        "observer.connection_overrides_denied",
    )

    require(
        type(lock_timeout_ms) is int
        and 100 <= lock_timeout_ms <= 5000,
        "observer.invalid_lock_timeout",
    )


def validate_intent(intent):
    require(
        isinstance(intent, dict),
        "observer.invalid_intent",
    )

    require(
        intent.get("schema")
        == "obrportal-publication-intent-v1",
        "observer.invalid_intent_schema",
    )

    required_text = (
        "competition_id",
        "application_id",
        "actor_id",
        "operation_id",
        "material_id",
        "version_id",
        "slot",
        "slot_key",
        "material_type",
        "key",
        "kind",
        "storage_key",
        "filename",
        "declared_content_type",
        "detected_content_type",
    )

    for field in required_text:
        value = intent.get(field)

        require(
            isinstance(value, str)
            and bool(value.strip()),
            "observer.invalid_intent_field",
        )

    for field in ("sha256", "request_sha256"):
        value = intent.get(field)

        require(
            isinstance(value, str)
            and re.fullmatch(r"[a-f0-9]{64}", value)
            is not None,
            "observer.invalid_intent_digest",
        )

    require(
        type(intent.get("size_bytes")) is int
        and intent["size_bytes"] > 0,
        "observer.invalid_intent_size",
    )

    require(
        type(intent.get("expected_application_version"))
        is int
        and intent["expected_application_version"] >= 2,
        "observer.invalid_application_version",
    )

    require(
        isinstance(intent.get("validation_result"), dict),
        "observer.invalid_validation_result",
    )


def validate_observation(result, intent):
    require(
        isinstance(result, dict),
        "observer.invalid_observation",
    )

    state = result.get("state")

    if state == "absent":

        require(
            set(result) == {"state"},
            "observer.invalid_absent_result",
        )

        return result

    if state == "conflict":

        code = result.get("code")

        require(
            set(result) == {"state", "code"}
            and isinstance(code, str)
            and re.fullmatch(
                r"reconciliation\.[a-z_]{1,100}",
                code,
            ) is not None,
            "observer.invalid_conflict_result",
        )

        return result

    require(
        state == "matching_record",
        "observer.unknown_observation_state",
    )

    require(
        result.get("operation_id")
        == intent["operation_id"]
        and result.get("version_id")
        == intent["version_id"],
        "observer.observation_identity_mismatch",
    )

    require(
        type(result.get("current")) is bool,
        "observer.invalid_current_flag",
    )

    response = result.get("response")

    require(
        isinstance(response, dict),
        "observer.invalid_observation_response",
    )

    for field in (
        "slot",
        "material_id",
        "version_id",
    ):
        require(
            response.get(field) == intent[field],
            "observer.response_identity_mismatch",
        )

    require(
        type(response.get("application_version")) is int
        and response["application_version"]
        == intent["expected_application_version"],
        "observer.application_version_mismatch",
    )

    require(
        type(response.get("version")) is int
        and response["version"] > 0,
        "observer.invalid_material_version",
    )

    require(
        type(response.get("replaced")) is bool,
        "observer.invalid_replacement_flag",
    )

    return result


async def verify_database_identity(
    session,
    expected_database,
    expected_user,
):
    identity = (
        await session.execute(
            text("""
                SELECT
                    current_database(),
                    current_user,
                    session_user,
                    current_schema(),
                    current_setting(
                        'transaction_read_only'
                    ),
                    current_setting(
                        'transaction_isolation'
                    ),
                    pg_is_in_recovery()
            """)
        )
    ).one()

    require(
        tuple(identity) == (
            expected_database,
            expected_user,
            expected_user,
            "public",
            "on",
            "read committed",
            False,
        ),
        "observer.database_identity_mismatch",
    )

    role = (
        await session.execute(
            text("""
                SELECT
                    rolsuper,
                    rolcreaterole,
                    rolcreatedb,
                    rolreplication,
                    rolbypassrls
                FROM pg_catalog.pg_roles
                WHERE rolname = current_user
            """)
        )
    ).one()

    require(
        tuple(role) == (
            False,
            False,
            False,
            False,
            False,
        ),
        "observer.privileged_role_denied",
    )


async def verify_table_permissions(session):
    allowed = (
        await session.execute(
            text("""
                SELECT count(*)
                FROM (
                    VALUES
                        ('competition_materials'),
                        ('competition_material_versions'),
                        ('competition_workflow_events'),
                        ('competition_application_events')
                ) AS required(name)
                JOIN pg_catalog.pg_class AS c
                    ON c.oid = to_regclass(
                        'public.' || required.name
                    )
                WHERE c.relkind IN ('r', 'p')
                  AND has_table_privilege(
                      c.oid,
                      'SELECT'
                  )
                  AND NOT has_table_privilege(
                      c.oid,
                      'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'
                  )
                  AND NOT has_any_column_privilege(
                      c.oid,
                      'INSERT,UPDATE,REFERENCES'
                  )
                  AND NOT pg_has_role(
                      c.relowner,
                      'MEMBER'
                  )
            """)
        )
    ).scalar_one()

    require(
        allowed == 4,
        "observer.table_permissions_invalid",
    )


async def _observe(
    *,
    intent,
    database_url,
    expected_database,
    expected_user,
    lock_timeout_ms,
):
    engine = create_async_engine(
        database_url,
        poolclass=NullPool,
        hide_parameters=True,
        echo=False,
        connect_args={
            "timeout": 5,
            "command_timeout": 12,
        },
    )

    try:
        async with AsyncSession(
            engine,
            autoflush=False,
            expire_on_commit=False,
        ) as observer:

            try:
                # The first application transaction command.
                # READ COMMITTED is essential after fence wait.
                await observer.execute(
                    text("""
                        SET TRANSACTION
                        ISOLATION LEVEL READ COMMITTED,
                        READ ONLY
                    """)
                )

                await observer.execute(
                    text("""
                        SET LOCAL statement_timeout = '10s'
                    """)
                )

                await observer.execute(
                    text("""
                        SELECT set_config(
                            'lock_timeout',
                            :timeout,
                            true
                        )
                    """),
                    {
                        "timeout":
                            str(lock_timeout_ms) + "ms"
                    },
                )

                await observer.execute(
                    text("""
                        SET LOCAL
                        search_path TO public, pg_temp
                    """)
                )

                await observer.execute(text("SET LOCAL row_security = off"))

                await verify_database_identity(
                    observer,
                    expected_database,
                    expected_user,
                )

                await verify_table_permissions(observer)

                # Reuse the exact accepted reconciliation.
                # Its transaction fence is not duplicated here.
                result = await inspect_record(
                    observer,
                    intent=intent,
                )

                return deepcopy(
                    validate_observation(result, intent)
                )

            finally:
                await observer.rollback()

    finally:
        await engine.dispose()


async def observe_publication(
    *,
    intent,
    database_url,
    expected_database,
    expected_user,
    lock_timeout_ms=3000,
):
    """Observe once using a new read-only PostgreSQL session.

    The caller must provide trusted connection configuration
    and a journal-bound intent.

    An observation does not establish storage integrity or
    authorize publication, retry, deletion or HTTP exposure.
    """

    try:
        validate_configuration(
            database_url,
            expected_database,
            expected_user,
            lock_timeout_ms,
        )

        validate_intent(intent)

        saved_intent = deepcopy(intent)

        return await asyncio.wait_for(
            _observe(
                intent=saved_intent,
                database_url=database_url,
                expected_database=expected_database,
                expected_user=expected_user,
                lock_timeout_ms=lock_timeout_ms,
            ),
            timeout=30,
        )

    except PublicationObserverError:
        raise

    except asyncio.TimeoutError:
        raise PublicationObserverError(
            "observer.deadline_exceeded"
        ) from None

    except DBAPIError as exc:

        sqlstate = getattr(
            exc.orig,
            "sqlstate",
            None,
        )

        if sqlstate == "55P03":
            code = "observer.database_fence_timeout"

        elif sqlstate == "57014":
            code = "observer.database_statement_timeout"

        else:
            code = "observer.database_failure"

        raise PublicationObserverError(code) from None

    except Exception:
        raise PublicationObserverError(
            "observer.execution_failure"
        ) from None
