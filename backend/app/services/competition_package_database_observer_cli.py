"""Internal stdin/stdout transport for publication observation.

Connection configuration comes exclusively from a trusted host.
Never expose this entry point as an HTTP endpoint.

One request, one observation, no writer, no retry.
"""

import asyncio
import base64
import json
import re
import sys
from uuid import UUID

from sqlalchemy.engine import URL

from app.services.competition_package_database_observer import (
    PublicationObserverError,
    observe_publication,
)


REQUEST_SCHEMA = "obrportal-observer-request-v1"
RESPONSE_SCHEMA = "obrportal-observer-response-v1"

MAX_JSON_BYTES = 262144
MAX_WIRE_BYTES = 350000
MAX_RESPONSE_BYTES = 65536


class TransportError(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise TransportError(code)


def unique_object(pairs):
    result = {}

    for key, value in pairs:
        require(
            key not in result,
            "transport.duplicate_json_key",
        )
        result[key] = value

    return result


def reject_constant(value):
    raise TransportError(
        "transport.invalid_json_constant"
    )


def exact_fields(value, expected, code):
    require(
        isinstance(value, dict)
        and set(value) == set(expected),
        code,
    )


def decode_request(raw):
    require(
        isinstance(raw, bytes)
        and 0 < len(raw) <= MAX_WIRE_BYTES,
        "transport.wire_size_invalid",
    )

    try:
        decoded = base64.b64decode(
            raw.strip(),
            validate=True,
        )
    except Exception:
        raise TransportError(
            "transport.invalid_base64"
        ) from None

    require(
        0 < len(decoded) <= MAX_JSON_BYTES,
        "transport.request_size_invalid",
    )

    try:
        request = json.loads(
            decoded.decode("utf-8"),
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    except TransportError:
        raise
    except Exception:
        raise TransportError(
            "transport.invalid_json"
        ) from None

    exact_fields(
        request,
        (
            "schema",
            "request_id",
            "connection",
            "intent",
            "lock_timeout_ms",
        ),
        "transport.request_fields_invalid",
    )

    require(
        request["schema"] == REQUEST_SCHEMA,
        "transport.request_schema_invalid",
    )

    request_id = request["request_id"]

    try:
        valid_id = (
            isinstance(request_id, str)
            and str(UUID(request_id)) == request_id
        )
    except Exception:
        valid_id = False

    require(
        valid_id,
        "transport.request_id_invalid",
    )

    connection = request["connection"]

    exact_fields(
        connection,
        (
            "host",
            "port",
            "database",
            "user",
            "password",
        ),
        "transport.connection_fields_invalid",
    )

    for field in (
        "host",
        "database",
        "user",
        "password",
    ):
        value = connection[field]

        require(
            isinstance(value, str)
            and 0 < len(value) <= 1024
            and bool(value.strip())
            and "\x00" not in value,
            "transport.connection_value_invalid",
        )

    require(
        type(connection["port"]) is int
        and 1 <= connection["port"] <= 65535,
        "transport.connection_port_invalid",
    )

    require(
        type(request["lock_timeout_ms"]) is int
        and 100 <= request["lock_timeout_ms"] <= 5000,
        "transport.lock_timeout_invalid",
    )

    require(
        isinstance(request["intent"], dict),
        "transport.intent_invalid",
    )

    return request


def project_observation(result):
    require(
        isinstance(result, dict),
        "transport.observation_invalid",
    )

    state = result.get("state")

    if state == "absent":
        exact_fields(
            result,
            ("state",),
            "transport.absent_fields_invalid",
        )
        return result

    if state == "conflict":
        exact_fields(
            result,
            ("state", "code"),
            "transport.conflict_fields_invalid",
        )

        require(
            isinstance(result["code"], str)
            and re.fullmatch(
                r"reconciliation\.[a-z_]{1,100}",
                result["code"],
            ) is not None,
            "transport.conflict_code_invalid",
        )

        return result

    require(
        state == "matching_record",
        "transport.observation_state_invalid",
    )

    exact_fields(
        result,
        (
            "state",
            "operation_id",
            "version_id",
            "current",
            "response",
        ),
        "transport.matching_fields_invalid",
    )

    response = result["response"]

    require(
        isinstance(response, dict),
        "transport.response_invalid",
    )

    fields = (
        "slot",
        "material_id",
        "version_id",
        "version",
        "application_version",
        "replaced",
    )

    require(
        all(field in response for field in fields),
        "transport.response_fields_missing",
    )

    # Only the fields consumed by the host journal
    # are allowed to cross the transport boundary.

    return {
        "state": state,
        "operation_id": result["operation_id"],
        "version_id": result["version_id"],
        "current": result["current"],
        "response": {
            field: response[field]
            for field in fields
        },
    }


async def handle_request(request):
    connection = request["connection"]

    database_url = URL.create(
        "postgresql+asyncpg",
        username=connection["user"],
        password=connection["password"],
        host=connection["host"],
        port=connection["port"],
        database=connection["database"],
    )

    observation = await observe_publication(
        intent=request["intent"],
        database_url=database_url,
        expected_database=connection["database"],
        expected_user=connection["user"],
        lock_timeout_ms=request["lock_timeout_ms"],
    )

    return {
        "schema": RESPONSE_SCHEMA,
        "request_id": request["request_id"],
        "observation": project_observation(
            observation
        ),
    }


def main(
    input_stream=None,
    output_stream=None,
    error_stream=None,
):
    if input_stream is None:
        input_stream = sys.stdin.buffer

    if output_stream is None:
        output_stream = sys.stdout

    if error_stream is None:
        error_stream = sys.stderr

    try:
        request = decode_request(
            input_stream.read(MAX_WIRE_BYTES + 1)
        )

        response = asyncio.run(
            handle_request(request)
        )

        encoded = json.dumps(
            response,
            ensure_ascii=True,
            allow_nan=False,
            separators=(",", ":"),
        )

        require(
            len(encoded) <= MAX_RESPONSE_BYTES,
            "transport.response_size_invalid",
        )

        output_stream.write(encoded + "\n")
        output_stream.flush()

        return 0

    except (TransportError, PublicationObserverError) as exc:

        code = str(exc)

        if re.fullmatch(
            r"(?:transport|observer)\.[a-z_][a-z0-9_]{0,99}",
            code,
        ) is None:
            code = "transport.execution_failure"

    except Exception:
        code = "transport.execution_failure"

    # No exception traceback, credentials, connection
    # URL, SQL parameters or participant data.

    error_stream.write(
        "OBSERVER_CLI_ERROR=" + code + "\n"
    )
    error_stream.flush()

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
