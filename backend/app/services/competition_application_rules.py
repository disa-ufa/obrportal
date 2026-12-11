from collections.abc import Mapping


class CompetitionValidationError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


DRAFT_FIELDS = {
    "position": 255,
    "organization_name": 512,
    "municipality": 255,
}


def normalize_text(value, *, field: str, maximum: int):
    if value is None:
        return None

    if not isinstance(value, str):
        raise CompetitionValidationError(
            f"{field}.invalid_type"
        )

    normalized = " ".join(value.split())

    if not normalized:
        return None

    if len(normalized) > maximum:
        raise CompetitionValidationError(
            f"{field}.too_long"
        )

    return normalized


def normalize_draft_payload(payload):
    if not isinstance(payload, Mapping):
        raise CompetitionValidationError(
            "application.invalid_payload"
        )

    unknown = set(payload) - set(DRAFT_FIELDS)

    if unknown:
        raise CompetitionValidationError(
            "application.unknown_fields"
        )

    return {
        field: normalize_text(
            value,
            field=field,
            maximum=DRAFT_FIELDS[field],
        )
        for field, value in payload.items()
    }


def assert_can_edit_draft(status: str):
    if status != "draft":
        raise CompetitionValidationError(
            "application.not_editable"
        )


def assert_can_submit(
    *,
    status: str,
    full_name: str | None,
    email: str | None,
    account_active: bool,
    email_verified: bool,
    position: str | None,
    organization_name: str | None,
    municipality: str | None,
    consent_verified: bool,
    registration_open: bool,
):
    if status != "draft":
        raise CompetitionValidationError(
            "application.invalid_submit_status"
        )

    if not account_active:
        raise CompetitionValidationError(
            "application.account_inactive"
        )

    if not email_verified:
        raise CompetitionValidationError(
            "application.email_not_verified"
        )

    if not registration_open:
        raise CompetitionValidationError(
            "application.registration_closed"
        )

    if not consent_verified:
        raise CompetitionValidationError(
            "application.consent_missing"
        )

    data = {
        "full_name_snapshot": normalize_text(
            full_name,
            field="full_name",
            maximum=255,
        ),
        "email_snapshot": normalize_text(
            email,
            field="email",
            maximum=320,
        ),
        "position": normalize_text(
            position,
            field="position",
            maximum=255,
        ),
        "organization_name": normalize_text(
            organization_name,
            field="organization_name",
            maximum=512,
        ),
        "municipality": normalize_text(
            municipality,
            field="municipality",
            maximum=255,
        ),
    }

    for field, value in data.items():
        if value is None:
            raise CompetitionValidationError(
                f"{field}.required"
            )

    return data
