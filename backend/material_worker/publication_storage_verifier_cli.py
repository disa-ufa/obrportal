"""Internal read-only publication storage verification transport.

The storage root is trusted launcher configuration.
It must never be accepted from the request or publication intent.
Requests are bounded Base64-encoded UTF-8 JSON.
Successful responses contain fresh storage evidence only.
"""

import base64
import binascii
import json
from pathlib import Path
import re
import sys
from uuid import UUID


REQUEST_SCHEMA = "obrportal-storage-request-v1"
RESPONSE_SCHEMA = "obrportal-storage-response-v1"

MAX_JSON_BYTES = 262144
MAX_WIRE_BYTES = 350000
MAX_RESPONSE_BYTES = 65536


class TransportError(ValueError):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def require(condition, code):

    if not condition:
        raise TransportError(code)


def unique_object(pairs):

    result = {}

    for name, value in pairs:

        require(
            name not in result,
            "transport.duplicate_json_key",
        )

        result[name] = value

    return result


def reject_constant(value):

    raise TransportError(
        "transport.invalid_json_constant"
    )


def canonical_uuid(value):

    try:

        return (
            type(value) is str
            and str(UUID(value)) == value
        )

    except (ValueError, TypeError, AttributeError):

        return False


def decode_request(raw):

    require(
        type(raw) is bytes
        and 0 < len(raw) <= MAX_WIRE_BYTES,
        "transport.request_size_invalid",
    )

    try:

        decoded = base64.b64decode(
            raw.strip(),
            validate=True,
        )

    except (ValueError, binascii.Error):

        raise TransportError(
            "transport.invalid_base64"
        ) from None

    require(
        0 < len(decoded) <= MAX_JSON_BYTES,
        "transport.request_size_invalid",
    )

    try:

        request = json.loads(
            decoded.decode("utf-8", errors="strict"),
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )

    except TransportError:

        raise

    except (
        ValueError,
        TypeError,
        UnicodeError,
        RecursionError,
    ):

        raise TransportError(
            "transport.invalid_json"
        ) from None

    require(
        type(request) is dict
        and set(request) == {
            "schema",
            "request_id",
            "intent",
        },
        "transport.request_fields_invalid",
    )

    require(
        request["schema"] == REQUEST_SCHEMA,
        "transport.request_schema_invalid",
    )

    require(
        canonical_uuid(request["request_id"]),
        "transport.request_id_invalid",
    )

    require(
        type(request["intent"]) is dict,
        "transport.intent_invalid",
    )

    return request


def handle_request(*, root, request):

    # Import inside the protected execution boundary.
    # An import failure must not emit a traceback.

    from publication_storage_verifier import (
        StorageVerificationError,
        verify_storage,
    )

    try:

        evidence = verify_storage(
            root=root,
            intent=request["intent"],
        )

    except StorageVerificationError as exc:

        code = exc.code

        require(
            type(code) is str
            and re.fullmatch(
                r"storage\.[a-z_][a-z0-9_]{0,99}",
                code,
            ) is not None,
            "transport.execution_failure",
        )

        raise TransportError(code) from None

    require(
        type(evidence) is dict
        and set(evidence) == {
            "source_sha256",
            "detected_content_type",
            "published",
            "preview",
        },
        "transport.evidence_fields_invalid",
    )

    return {
        "schema": RESPONSE_SCHEMA,
        "request_id": request["request_id"],
        "evidence": evidence,
    }


def main(
    *,
    root,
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

        require(
            isinstance(root, Path)
            and root.is_absolute(),
            "transport.invalid_root_configuration",
        )

        raw = input_stream.read(
            MAX_WIRE_BYTES + 1
        )

        request = decode_request(raw)

        response = handle_request(
            root=root,
            request=request,
        )

        encoded = json.dumps(
            response,
            ensure_ascii=True,
            allow_nan=False,
            separators=(",", ":"),
        )

        require(
            len(encoded.encode("ascii"))
            <= MAX_RESPONSE_BYTES,
            "transport.response_size_invalid",
        )

        output_stream.write(encoded + "\n")
        output_stream.flush()

        return 0

    except TransportError as exc:

        code = exc.code

        if (
            type(code) is not str
            or re.fullmatch(
                r"(?:transport|storage)\.[a-z_][a-z0-9_]{0,99}",
                code,
            ) is None
        ):

            code = "transport.execution_failure"

    except Exception:

        code = "transport.execution_failure"

    error_stream.write(
        "STORAGE_CLI_ERROR=" + code + "\n"
    )

    error_stream.flush()

    return 2


if __name__ == "__main__":

    if len(sys.argv) != 2:

        sys.stderr.write(
            "STORAGE_CLI_ERROR="
            "transport.invalid_root_configuration\n"
        )

        raise SystemExit(2)

    raise SystemExit(
        main(root=Path(sys.argv[1]))
    )
