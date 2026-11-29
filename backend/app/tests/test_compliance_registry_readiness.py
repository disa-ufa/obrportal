from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.compliance_registry_contract import (
    REGISTRY_FRDO,
    REGISTRY_MINTRUD,
)
from app.services.compliance_registry_readiness import (
    evaluate_registry_readiness,
)


def completed_enrollment(
    *,
    enrollment_id: str = "enrollment-1",
):
    return SimpleNamespace(
        id=enrollment_id,
        status="completed",
        completed_at=datetime.now(
            timezone.utc
        ),
    )


def course():
    return SimpleNamespace(
        title="???????????? ???????? ????",
    )


def learner():
    return SimpleNamespace(
        id="learner-1",
        full_name="?????? ???? ????????",
    )


def profile(**overrides):
    values = {
        "last_name": "\u0418\u0432\u0430\u043d\u043e\u0432",
        "first_name": "\u0418\u0432\u0430\u043d",
        "middle_name": "\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
        "birth_date": date(
            1990,
            1,
            2,
        ),
        "sex": "male",
        "citizenship_country_code": "643",
        "snils": None,
    }

    values.update(overrides)

    return SimpleNamespace(
        **values
    )


def document(
    *,
    enrollment_id: str = "enrollment-1",
    status: str = "draft",
    revoked_at=None,
):
    return SimpleNamespace(
        enrollment_id=enrollment_id,
        document_number="AUTO-TEST-001",
        document_type="?????????????",
        title="????????",
        status=status,
        revoked_at=revoked_at,
        storage_path="documents/test.pdf",
    )


def mintrud_context(**overrides):
    values = {
        "reporting_scenario": (
            "external_training_provider"
        ),
        "profession_or_position": "engineer",
        "employer_name": "Employer LLC",
        "employer_inn": "0274000000",
        "knowledge_check_result": "satisfactory",
        "knowledge_check_date": date(
            2026,
            9,
            5,
        ),
        "protocol_number": "OT-2026-001",
    }

    values.update(overrides)

    return SimpleNamespace(
        **values
    )


def mintrud_program(
    *,
    learn_program_id: int = 1,
    schema_version: str = "1.0.9",
    is_active: bool = True,
):
    return SimpleNamespace(
        id="mintrud-program-1",
        learn_program_id=learn_program_id,
        code="PROGRAM-1",
        title="Mintrud Program 1",
        schema_version=schema_version,
        is_active=is_active,
    )


def test_frdo_is_ready_with_minimum_supported_data() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils=None,
        ),
        document=document(
            status="draft",
        ),
        organization=None,
    )

    assert result.is_ready is True
    assert result.issues == ()
    assert result.error_codes == ()
    assert result.as_error_payload() == []


def test_frdo_does_not_require_snils_when_absent() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils=None,
        ),
        document=document(),
    )

    assert result.is_ready is True
    assert (
        "learner_profile.snils_missing"
        not in result.error_codes
    )


def test_frdo_document_publication_status_is_separate() -> None:
    draft = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(),
        document=document(
            status="draft",
        ),
    )

    available = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(),
        document=document(
            status="available",
        ),
    )

    assert draft.is_ready is True
    assert available.is_ready is True


def test_frdo_missing_profile_blocks_readiness() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=None,
        document=document(),
    )

    assert result.is_ready is False
    assert (
        "learner_profile.missing"
        in result.error_codes
    )


@pytest.mark.parametrize(
    ("overrides", "expected_code"),
    [
        (
            {"last_name": None},
            "learner_profile.last_name_missing",
        ),
        (
            {"first_name": "   "},
            "learner_profile.first_name_missing",
        ),
        (
            {"birth_date": None},
            "learner_profile.birth_date_missing",
        ),
        (
            {"sex": None},
            "learner_profile.sex_missing",
        ),
        (
            {"sex": "unknown"},
            "learner_profile.sex_invalid",
        ),
        (
            {"citizenship_country_code": None},
            (
                "learner_profile."
                "citizenship_country_code_missing"
            ),
        ),
        (
            {"citizenship_country_code": "RUS"},
            (
                "learner_profile."
                "citizenship_country_code_invalid"
            ),
        ),
        (
            {"citizenship_country_code": "64"},
            (
                "learner_profile."
                "citizenship_country_code_invalid"
            ),
        ),
    ],
)
def test_frdo_identity_gaps_are_explicit(
    overrides,
    expected_code,
) -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            **overrides
        ),
        document=document(),
    )

    assert result.is_ready is False
    assert expected_code in result.error_codes


def test_frdo_rejects_document_from_other_enrollment() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(),
        document=document(
            enrollment_id="different-enrollment",
        ),
    )

    assert result.is_ready is False
    assert (
        "document.enrollment_mismatch"
        in result.error_codes
    )


def test_frdo_revoked_document_blocks_readiness() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(),
        document=document(
            revoked_at=datetime.now(
                timezone.utc
            ),
        ),
    )

    assert result.is_ready is False
    assert "document.revoked" in result.error_codes


def test_incomplete_enrollment_blocks_frdo_readiness() -> None:
    enrollment = completed_enrollment()
    enrollment.status = "active"
    enrollment.completed_at = None

    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=course(),
        learner=learner(),
        learner_profile=profile(),
        document=document(),
    )

    assert result.is_ready is False
    assert (
        "enrollment.not_completed"
        in result.error_codes
    )
    assert (
        "enrollment.completed_at_missing"
        in result.error_codes
    )


def test_mintrud_external_provider_is_ready_with_complete_data() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(),
    )

    assert result.is_ready is True
    assert result.error_codes == ()


def test_mintrud_employer_self_training_does_not_require_employer_fields() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(
            reporting_scenario=(
                "employer_self_training"
            ),
            employer_name=None,
            employer_inn=None,
        ),
    )

    assert result.is_ready is True
    assert result.error_codes == ()


def test_mintrud_missing_context_blocks_readiness() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=None,
    )

    assert result.is_ready is False
    assert (
        "mintrud.context_missing"
        in result.error_codes
    )


def test_mintrud_missing_profile_is_reported_with_complete_context() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=None,
        mintrud_context=mintrud_context(),
    )

    assert result.is_ready is False

    assert (
        "learner_profile.missing"
        in result.error_codes
    )

    assert (
        "mintrud.context_missing"
        not in result.error_codes
    )


@pytest.mark.parametrize(
    ("profile_overrides", "expected_code"),
    [
        (
            {"last_name": None},
            "learner_profile.last_name_missing",
        ),
        (
            {"first_name": None},
            "learner_profile.first_name_missing",
        ),
        (
            {"snils": None},
            "learner_profile.snils_missing",
        ),
    ],
)
def test_mintrud_identity_gaps_are_explicit(
    profile_overrides,
    expected_code,
) -> None:
    values = {
        "snils": "112-233-445 95",
    }

    values.update(
        profile_overrides
    )

    learner_profile = profile(
        **values
    )

    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=learner_profile,
        mintrud_context=mintrud_context(),
    )

    assert result.is_ready is False

    assert (
        expected_code
        in result.error_codes
    )


@pytest.mark.parametrize(
    ("context_overrides", "expected_code"),
    [
        (
            {
                "reporting_scenario": None,
            },
            "mintrud.reporting_scenario_missing",
        ),
        (
            {
                "reporting_scenario": "unknown",
            },
            "mintrud.reporting_scenario_invalid",
        ),
        (
            {
                "profession_or_position": None,
            },
            (
                "mintrud."
                "profession_or_position_missing"
            ),
        ),
        (
            {
                "knowledge_check_result": None,
            },
            (
                "mintrud."
                "knowledge_check_result_missing"
            ),
        ),
        (
            {
                "knowledge_check_result": "passed",
            },
            (
                "mintrud."
                "knowledge_check_result_invalid"
            ),
        ),
        (
            {
                "knowledge_check_date": None,
            },
            (
                "mintrud."
                "knowledge_check_date_missing"
            ),
        ),
        (
            {
                "protocol_number": None,
            },
            "mintrud.protocol_number_missing",
        ),
    ],
)
def test_mintrud_context_gaps_are_explicit(
    context_overrides,
    expected_code,
) -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(
            **context_overrides
        ),
    )

    assert result.is_ready is False

    assert (
        expected_code
        in result.error_codes
    )


@pytest.mark.parametrize(
    ("context_overrides", "expected_code"),
    [
        (
            {
                "employer_name": None,
            },
            "mintrud.employer_name_missing",
        ),
        (
            {
                "employer_inn": None,
            },
            "mintrud.employer_inn_missing",
        ),
    ],
)
def test_mintrud_external_provider_requires_sending_employer(
    context_overrides,
    expected_code,
) -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(
            **context_overrides
        ),
    )

    assert result.is_ready is False

    assert (
        expected_code
        in result.error_codes
    )


def test_organization_is_not_inferred_as_mintrud_employer() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        mintrud_learn_programs=(
            mintrud_program(),
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        organization=SimpleNamespace(
            name="Learning organization",
            inn="0274999999",
        ),
        mintrud_context=mintrud_context(
            employer_name=None,
            employer_inn=None,
        ),
    )

    assert result.is_ready is False

    assert (
        "mintrud.employer_name_missing"
        in result.error_codes
    )

    assert (
        "mintrud.employer_inn_missing"
        in result.error_codes
    )



def test_mintrud_missing_learn_program_blocks_readiness() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(),
        mintrud_learn_programs=(),
    )

    assert result.is_ready is False
    assert (
        "mintrud.learn_program_missing"
        in result.error_codes
    )


@pytest.mark.parametrize(
    "learn_program_id",
    [
        5,
        30,
        999999,
    ],
)
def test_mintrud_program_outside_v109_domain_does_not_satisfy_readiness(
    learn_program_id,
) -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(
                name="Test Reporting Org",
                inn="0274000000",
            )
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(),
        mintrud_learn_programs=(
            mintrud_program(
                learn_program_id=learn_program_id,
            ),
        ),
    )

    assert result.is_ready is False
    assert (
        "mintrud.learn_program_missing"
        in result.error_codes
    )



def test_mintrud_inactive_program_does_not_satisfy_readiness() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(),
        mintrud_learn_programs=(
            mintrud_program(
                is_active=False,
            ),
        ),
    )

    assert result.is_ready is False
    assert (
        "mintrud.learn_program_missing"
        in result.error_codes
    )


def test_mintrud_other_schema_program_does_not_satisfy_readiness() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_MINTRUD,
        mintrud_reporting_organization=(
            SimpleNamespace(name="Test Reporting Org", inn="0274000000")
        ),
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils="112-233-445 95",
        ),
        mintrud_context=mintrud_context(),
        mintrud_learn_programs=(
            mintrud_program(
                schema_version="1.0.8",
            ),
        ),
    )

    assert result.is_ready is False
    assert (
        "mintrud.learn_program_missing"
        in result.error_codes
    )


def test_frdo_does_not_require_mintrud_learn_program() -> None:
    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=completed_enrollment(),
        course=course(),
        learner=learner(),
        learner_profile=profile(
            snils=None,
        ),
        document=document(),
        mintrud_learn_programs=(),
    )

    assert result.is_ready is True
    assert (
        "mintrud.learn_program_missing"
        not in result.error_codes
    )


def test_unknown_registry_is_rejected() -> None:
    with pytest.raises(
        ValueError,
        match="Unsupported registry",
    ):
        evaluate_registry_readiness(
            registry="unknown",
            enrollment=completed_enrollment(),
            course=course(),
            learner=learner(),
            learner_profile=profile(),
            document=document(),
        )



def test_frdo_po_official_contract_ready() -> None:
    enrollment = completed_enrollment()
    enrollment.started_at = datetime(
        2026,
        1,
        10,
        tzinfo=timezone.utc,
    )

    po_course = SimpleNamespace(
        title="PO test",
        regulatory_program_type=(
            "vocational_training"
        ),
        hours=40,
    )

    po_document = SimpleNamespace(
        enrollment_id="enrollment-1",
        document_series="NO-SERIES",
        document_number="PO-001",
        document_type="Certificate",
        issued_at=date(
            2026,
            9,
            1,
        ),
        registration_number="REG-PO-001",
        revoked_at=None,
    )

    po_profile = profile(
        middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
        snils="112-233-445 95",
        citizenship_country_code="643",
    )

    context = SimpleNamespace(
        document_status="Original",
        loss_confirmation="No",
        exchange_confirmation="No",
        destruction_confirmation="No",
        study_form="Full-time",
        funding_source="Paid",
        education_delivery_form="In organization",
        po_document_type=(
            "\u0421\u0432\u0438\u0434\u0435\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e "
            "\u043e \u043f\u0440\u043e\u0444\u0435\u0441\u0441\u0438\u0438 "
            "\u0440\u0430\u0431\u043e\u0447\u0435\u0433\u043e, "
            "\u0434\u043e\u043b\u0436\u043d\u043e\u0441\u0442\u0438 "
            "\u0441\u043b\u0443\u0436\u0430\u0449\u0435\u0433\u043e"
        ),
        po_program_type="Initial training",
        po_profession="\u0412\u043e\u0434\u0438\u0442\u0435\u043b\u044c \u0430\u0432\u0442\u043e\u043c\u043e\u0431\u0438\u043b\u044f",
        po_qualification=None,
        dpo_professional_activity_area=None,
        dpo_enlarged_specialty_group=None,
        dpo_qualification=None,
        prior_education_snapshot_json=None,
        original_document_snapshot_json=None,
    )

    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=po_course,
        learner=learner(),
        learner_profile=po_profile,
        document=po_document,
        frdo_context=context,
    )

    assert result.is_ready is True
    assert result.error_codes == ()


def test_frdo_po_requires_context_and_legal_document_fields() -> None:
    enrollment = completed_enrollment()
    enrollment.started_at = datetime(
        2026,
        1,
        10,
        tzinfo=timezone.utc,
    )

    po_course = SimpleNamespace(
        title="PO test",
        regulatory_program_type=(
            "vocational_training"
        ),
        hours=40,
    )

    po_document = SimpleNamespace(
        enrollment_id="enrollment-1",
        document_series=None,
        document_number="PO-001",
        document_type="Certificate",
        issued_at=None,
        registration_number=None,
        revoked_at=None,
    )

    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=po_course,
        learner=learner(),
        learner_profile=profile(
            middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
            snils=None,
        ),
        document=po_document,
        frdo_context=None,
    )

    assert result.is_ready is False

    assert {
        "document.series_missing",
        "document.issued_at_missing",
        "document.registration_number_missing",
        "frdo.context_missing",
    }.issubset(
        set(
            result.error_codes
        )
    )


def test_frdo_po_requires_six_hours_and_po_fields() -> None:
    enrollment = completed_enrollment()
    enrollment.started_at = datetime(
        2026,
        1,
        10,
        tzinfo=timezone.utc,
    )

    po_course = SimpleNamespace(
        title="PO test",
        regulatory_program_type=(
            "vocational_training"
        ),
        hours=5,
    )

    po_document = SimpleNamespace(
        enrollment_id="enrollment-1",
        document_series="S",
        document_number="PO-002",
        document_type="Certificate",
        issued_at=date(
            2026,
            9,
            1,
        ),
        registration_number="REG-PO-002",
        revoked_at=None,
    )

    context = SimpleNamespace(
        document_status="Original",
        loss_confirmation="No",
        exchange_confirmation="No",
        destruction_confirmation="No",
        study_form="Full-time",
        funding_source="Paid",
        education_delivery_form="In organization",
        po_document_type=(
            "\u0421\u0432\u0438\u0434\u0435\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e "
            "\u043e \u043f\u0440\u043e\u0444\u0435\u0441\u0441\u0438\u0438 "
            "\u0440\u0430\u0431\u043e\u0447\u0435\u0433\u043e, "
            "\u0434\u043e\u043b\u0436\u043d\u043e\u0441\u0442\u0438 "
            "\u0441\u043b\u0443\u0436\u0430\u0449\u0435\u0433\u043e"
        ),
        po_program_type=None,
        po_profession=None,
        po_qualification=None,
        dpo_professional_activity_area=None,
        dpo_enlarged_specialty_group=None,
        dpo_qualification=None,
        prior_education_snapshot_json=None,
        original_document_snapshot_json=None,
    )

    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=po_course,
        learner=learner(),
        learner_profile=profile(
            middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
            snils="112-233-445 95",
        ),
        document=po_document,
        frdo_context=context,
    )

    assert result.is_ready is False

    assert {
        "frdo.po.hours_below_minimum",
        "frdo.po.profession_missing",
    }.issubset(
        set(
            result.error_codes
        )
    )


def test_frdo_post_2021_russian_document_requires_valid_snils() -> None:
    enrollment = completed_enrollment()
    enrollment.started_at = datetime(
        2026,
        1,
        10,
        tzinfo=timezone.utc,
    )

    po_course = SimpleNamespace(
        title="PO test",
        regulatory_program_type=(
            "vocational_training"
        ),
        hours=40,
    )

    po_document = SimpleNamespace(
        enrollment_id="enrollment-1",
        document_series="S",
        document_number="PO-003",
        document_type="Certificate",
        issued_at=date(
            2026,
            9,
            1,
        ),
        registration_number="REG-PO-003",
        revoked_at=None,
    )

    context = SimpleNamespace(
        document_status="Original",
        loss_confirmation="No",
        exchange_confirmation="No",
        destruction_confirmation="No",
        study_form="Full-time",
        funding_source="Paid",
        education_delivery_form="In organization",
        po_document_type=(
            "\u0421\u0432\u0438\u0434\u0435\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e "
            "\u043e \u043f\u0440\u043e\u0444\u0435\u0441\u0441\u0438\u0438 "
            "\u0440\u0430\u0431\u043e\u0447\u0435\u0433\u043e, "
            "\u0434\u043e\u043b\u0436\u043d\u043e\u0441\u0442\u0438 "
            "\u0441\u043b\u0443\u0436\u0430\u0449\u0435\u0433\u043e"
        ),
        po_program_type="Initial training",
        po_profession="\u0412\u043e\u0434\u0438\u0442\u0435\u043b\u044c \u0430\u0432\u0442\u043e\u043c\u043e\u0431\u0438\u043b\u044f",
        po_qualification=None,
        dpo_professional_activity_area=None,
        dpo_enlarged_specialty_group=None,
        dpo_qualification=None,
        prior_education_snapshot_json=None,
        original_document_snapshot_json=None,
    )

    missing = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=po_course,
        learner=learner(),
        learner_profile=profile(
            middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
            snils=None,
            citizenship_country_code="643",
        ),
        document=po_document,
        frdo_context=context,
    )

    invalid = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=po_course,
        learner=learner(),
        learner_profile=profile(
            middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
            snils="111-111-111 11",
            citizenship_country_code="643",
        ),
        document=po_document,
        frdo_context=context,
    )

    assert (
        "learner_profile.snils_missing"
        in missing.error_codes
    )

    assert (
        "learner_profile.snils_invalid"
        in invalid.error_codes
    )


def test_frdo_dpo_fails_closed_when_production_contract_unconfirmed() -> None:
    enrollment = completed_enrollment()
    enrollment.started_at = datetime(
        2026,
        1,
        10,
        tzinfo=timezone.utc,
    )

    dpo_course = SimpleNamespace(
        title="DPO test",
        regulatory_program_type=(
            "dpo_advanced_training"
        ),
        hours=72,
    )

    dpo_document = SimpleNamespace(
        enrollment_id="enrollment-1",
        document_series="DPO",
        document_number="DPO-001",
        document_type="Certificate",
        issued_at=date(
            2026,
            9,
            1,
        ),
        registration_number="REG-DPO-001",
        revoked_at=None,
    )

    context = SimpleNamespace(
        document_status="Original",
        loss_confirmation="No",
        exchange_confirmation="No",
        destruction_confirmation="No",
        study_form="Full-time",
        funding_source="Paid",
        education_delivery_form="In organization",
        po_document_type=(
            "\u0421\u0432\u0438\u0434\u0435\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e "
            "\u043e \u043f\u0440\u043e\u0444\u0435\u0441\u0441\u0438\u0438 "
            "\u0440\u0430\u0431\u043e\u0447\u0435\u0433\u043e, "
            "\u0434\u043e\u043b\u0436\u043d\u043e\u0441\u0442\u0438 "
            "\u0441\u043b\u0443\u0436\u0430\u0449\u0435\u0433\u043e"
        ),
        po_program_type=None,
        po_profession=None,
        po_qualification=None,
        dpo_professional_activity_area=(
            "Reference-only activity"
        ),
        dpo_enlarged_specialty_group=(
            "Reference-only group"
        ),
        dpo_qualification=(
            "Reference-only qualification"
        ),
        prior_education_snapshot_json={
            "education_level": "Higher education",
            "diploma_last_name": "Tester",
            "diploma_series": "AA",
            "diploma_number": "100",
        },
        original_document_snapshot_json=None,
    )

    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=dpo_course,
        learner=learner(),
        learner_profile=profile(
            middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
            snils="112-233-445 95",
        ),
        document=dpo_document,
        frdo_context=context,
    )

    assert result.is_ready is False

    assert (
        "frdo.dpo.production_contract_unconfirmed"
        in set(
            result.error_codes
        )
    )

    unverified_errors = {
        (
            "frdo.dpo."
            "professional_activity_area_missing"
        ),
        (
            "frdo.dpo."
            "enlarged_specialty_group_missing"
        ),
        "frdo.dpo.qualification_missing",
        "frdo.dpo.prior_education",
    }

    assert not (
        unverified_errors
        & set(
            result.error_codes
        )
    )


def test_frdo_duplicate_requires_original_document_snapshot() -> None:
    enrollment = completed_enrollment()
    enrollment.started_at = datetime(
        2026,
        1,
        10,
        tzinfo=timezone.utc,
    )

    po_course = SimpleNamespace(
        title="PO test",
        regulatory_program_type=(
            "vocational_training"
        ),
        hours=40,
    )

    po_document = SimpleNamespace(
        enrollment_id="enrollment-1",
        document_series="S",
        document_number="PO-004",
        document_type="Certificate",
        issued_at=date(
            2026,
            9,
            1,
        ),
        registration_number="REG-PO-004",
        revoked_at=None,
    )

    context = SimpleNamespace(
        document_status="Duplicate",
        loss_confirmation="No",
        exchange_confirmation="No",
        destruction_confirmation="No",
        study_form="Full-time",
        funding_source="Paid",
        education_delivery_form="In organization",
        po_document_type=(
            "\u0421\u0432\u0438\u0434\u0435\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e "
            "\u043e \u043f\u0440\u043e\u0444\u0435\u0441\u0441\u0438\u0438 "
            "\u0440\u0430\u0431\u043e\u0447\u0435\u0433\u043e, "
            "\u0434\u043e\u043b\u0436\u043d\u043e\u0441\u0442\u0438 "
            "\u0441\u043b\u0443\u0436\u0430\u0449\u0435\u0433\u043e"
        ),
        po_program_type="Initial training",
        po_profession="\u0412\u043e\u0434\u0438\u0442\u0435\u043b\u044c \u0430\u0432\u0442\u043e\u043c\u043e\u0431\u0438\u043b\u044f",
        po_qualification=None,
        dpo_professional_activity_area=None,
        dpo_enlarged_specialty_group=None,
        dpo_qualification=None,
        prior_education_snapshot_json=None,
        original_document_snapshot_json=None,
    )

    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=po_course,
        learner=learner(),
        learner_profile=profile(
            middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
            snils="112-233-445 95",
        ),
        document=po_document,
        frdo_context=context,
    )

    assert result.is_ready is False

    assert (
        "frdo.original_document"
        in result.error_codes
    )


def test_frdo_po_generic_budget_rejected_before_approval() -> None:
    enrollment = completed_enrollment()
    enrollment.started_at = datetime(
        2026,
        1,
        10,
        tzinfo=timezone.utc,
    )

    po_course = SimpleNamespace(
        title="PO test",
        regulatory_program_type=(
            "vocational_training"
        ),
        hours=40,
    )

    po_document = SimpleNamespace(
        enrollment_id="enrollment-1",
        document_series="NO-SERIES",
        document_number="PO-001",
        document_type="Certificate",
        issued_at=date(
            2026,
            9,
            1,
        ),
        registration_number="REG-PO-001",
        revoked_at=None,
    )

    po_profile = profile(
        middle_name="\u0418\u0432\u0430\u043d\u043e\u0432\u0438\u0447",
        snils="112-233-445 95",
        citizenship_country_code="643",
    )

    context = SimpleNamespace(
        document_status="Original",
        loss_confirmation="No",
        exchange_confirmation="No",
        destruction_confirmation="No",
        study_form="Full-time",
        funding_source="budget",
        education_delivery_form="In organization",
        po_document_type=(
            "\u0421\u0432\u0438\u0434\u0435\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e "
            "\u043e \u043f\u0440\u043e\u0444\u0435\u0441\u0441\u0438\u0438 "
            "\u0440\u0430\u0431\u043e\u0447\u0435\u0433\u043e, "
            "\u0434\u043e\u043b\u0436\u043d\u043e\u0441\u0442\u0438 "
            "\u0441\u043b\u0443\u0436\u0430\u0449\u0435\u0433\u043e"
        ),
        po_program_type="Initial training",
        po_profession="\u0412\u043e\u0434\u0438\u0442\u0435\u043b\u044c \u0430\u0432\u0442\u043e\u043c\u043e\u0431\u0438\u043b\u044f",
        po_qualification=None,
        dpo_professional_activity_area=None,
        dpo_enlarged_specialty_group=None,
        dpo_qualification=None,
        prior_education_snapshot_json=None,
        original_document_snapshot_json=None,
    )

    result = evaluate_registry_readiness(
        registry=REGISTRY_FRDO,
        enrollment=enrollment,
        course=po_course,
        learner=learner(),
        learner_profile=po_profile,
        document=po_document,
        frdo_context=context,
    )

    assert result.is_ready is False
    assert "frdo.funding_source_unsupported" in result.error_codes
