"""Canonical identity for external Mintrud registration requests.

Pure contract only. No database, network, filesystem or write authority.

A matching receipt is only a replay candidate. A future coordinated
database boundary must verify the actual committed rows, audit history,
evidence authenticity and caller permissions before returning success.
"""

from datetime import date
from hashlib import sha256
import json
from re import fullmatch
from uuid import UUID


class ExternalRegistrationReplayError(ValueError):
    pass


REQUEST_SCHEMA = "obrportal.mintrud.external_request.v1"
RECEIPT_SCHEMA = "obrportal.mintrud.external_receipt.v1"

SOURCE_STATUSES = frozenset({
    "pending_data",
    "ready",
    "approved",
})

REQUEST_FIELDS = frozenset({
    "operation_id",
    "actor_user_id",
    "protocol_id",
    "expected_snapshot_sha256",
    "external_set_id",
    "registered_on",
    "evidence_sha256",
    "records",
})

RECORD_FIELDS = frozenset({
    "member_id",
    "enrollment_id",
    "obligation_id",
    "external_id",
    "expected_status",
    "expected_approval_event_id",
    "expected_approval_fingerprint",
})


def _require(condition, code):
    if not condition:
        raise ExternalRegistrationReplayError(code)


def _uuid(value, version=None):
    try:
        if type(value) is not str:
            return False

        parsed = UUID(value)

        return (
            parsed.int != 0
            and str(parsed) == value
            and (
                version is None
                or parsed.version == version
            )
        )

    except (ValueError, TypeError, AttributeError):
        return False


def _hash(value):
    return (
        type(value) is str
        and fullmatch(r"[0-9a-f]{64}", value) is not None
    )


def _number(value):
    return (
        type(value) is str
        and fullmatch(r"[1-9][0-9]{0,31}", value)
            is not None
    )


def _date(value):
    try:
        return (
            type(value) is str
            and date.fromisoformat(value).isoformat() == value
        )
    except (ValueError, TypeError):
        return False


def normalize_request(request):
    """Return a detached, canonical request with exact field scope."""

    _require(
        type(request) is dict
        and set(request) == REQUEST_FIELDS,
        "replay.invalid_request_fields",
    )

    _require(
        _uuid(request["operation_id"], version=4),
        "replay.invalid_operation_id",
    )

    for field in ("actor_user_id", "protocol_id"):

        _require(
            _uuid(request[field]),
            "replay.invalid_" + field,
        )

    for field in (
        "expected_snapshot_sha256",
        "evidence_sha256",
    ):

        _require(
            _hash(request[field]),
            "replay.invalid_" + field,
        )

    _require(
        _number(request["external_set_id"]),
        "replay.invalid_external_set_id",
    )

    _require(
        _date(request["registered_on"]),
        "replay.invalid_registered_on",
    )

    records = request["records"]

    # The existing signed protocol contract permits at most 100 people.
    _require(
        isinstance(records, (list, tuple))
        and 1 <= len(records) <= 100,
        "replay.invalid_record_count",
    )

    normalized = []

    for record in records:

        _require(
            type(record) is dict
            and set(record) == RECORD_FIELDS,
            "replay.invalid_record_fields",
        )

        for field in (
            "member_id",
            "enrollment_id",
            "obligation_id",
        ):

            _require(
                _uuid(record[field]),
                "replay.invalid_" + field,
            )

        _require(
            _number(record["external_id"]),
            "replay.invalid_external_id",
        )

        status = record["expected_status"]

        _require(
            type(status) is str
            and status in SOURCE_STATUSES,
            "replay.invalid_source_status",
        )

        approval = record["expected_approval_event_id"]
        fingerprint = record["expected_approval_fingerprint"]

        if status == "approved":

            _require(
                _uuid(approval, version=4)
                and _hash(fingerprint),
                "replay.invalid_approval_baseline",
            )

        else:

            _require(
                approval is None
                and fingerprint is None,
                "replay.unexpected_approval_baseline",
            )

        normalized.append(dict(record))

    for field in (
        "member_id",
        "enrollment_id",
        "obligation_id",
        "external_id",
    ):

        values = [row[field] for row in normalized]

        _require(
            len(set(values)) == len(values),
            "replay.duplicate_" + field,
        )

    result = dict(request)

    result["records"] = sorted(
        normalized,
        key=lambda row: row["obligation_id"],
    )

    return result


def fingerprint_request(request):
    """Order-independent identity of all immutable request fields."""

    normalized = normalize_request(request)

    canonical = json.dumps(
        {
            "schema": REQUEST_SCHEMA,
            "request": normalized,
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")

    return sha256(canonical).hexdigest()


def build_receipt_identity(request):
    """Proposed receipt identity, NOT evidence of a database COMMIT."""

    normalized = normalize_request(request)

    return {
        "schema": RECEIPT_SCHEMA,
        "request": normalized,
        "request_sha256": fingerprint_request(normalized),
    }


def classify_request(*, request, stored_receipt):
    """Classify identity; never authorize a write or report COMMIT."""

    expected = build_receipt_identity(request)

    if stored_receipt is None:

        return {
            "classification": "new_candidate",
            "request_sha256": expected["request_sha256"],
            "write_authorized": False,
            "commit_confirmed": False,
        }

    _require(
        type(stored_receipt) is dict
        and set(stored_receipt) == {
            "schema",
            "request",
            "request_sha256",
        }
        and stored_receipt["schema"] == RECEIPT_SCHEMA,
        "replay.invalid_stored_receipt",
    )

    actual = build_receipt_identity(
        stored_receipt["request"]
    )

    _require(
        stored_receipt == actual,
        "replay.stored_receipt_integrity_failed",
    )

    _require(
        actual["request"]["operation_id"]
            == expected["request"]["operation_id"],
        "replay.operation_identity_mismatch",
    )

    _require(
        actual == expected,
        "replay.request_conflict",
    )

    return {
        "classification": "replay_candidate",
        "request_sha256": expected["request_sha256"],
        "write_authorized": False,
        "commit_confirmed": False,
    }
