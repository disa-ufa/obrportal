from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class AdminRoleItem(BaseModel):
    id: str
    code: str
    name: str
    description: str | None = None


class AdminPermissionItem(BaseModel):
    id: str
    code: str
    name: str
    description: str | None = None


class AdminRolePermissionItem(BaseModel):
    id: str
    role_permission_id: str
    code: str
    name: str


class AdminRoleDetail(AdminRoleItem):
    permissions: list[AdminRolePermissionItem]
    created_at: datetime
    updated_at: datetime


class AdminRoleCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=512)


class AdminRoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=512)


class AdminDeleteResult(BaseModel):
    status: str
    id: str

class AdminPermissionRoleItem(BaseModel):
    id: str
    code: str
    name: str
    description: str | None = None


class AdminPermissionDetail(AdminPermissionItem):
    roles: list[AdminPermissionRoleItem]
    created_at: datetime
    updated_at: datetime


class AdminUserRoleItem(BaseModel):
    id: str
    role_id: str
    code: str
    name: str
    organization_id: str | None = None


class AdminUserItem(BaseModel):
    id: str
    email: str
    phone: str | None = None
    full_name: str | None = None
    is_active: bool
    is_email_verified: bool
    mfa_enabled: bool
    roles: list[AdminUserRoleItem]


class AdminUserDetail(AdminUserItem):
    created_at: datetime
    updated_at: datetime


class AdminUserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    is_active: bool = True
    is_email_verified: bool = False


class AdminUserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    is_email_verified: bool | None = None


class AdminUserPasswordUpdate(BaseModel):
    password: str = Field(min_length=8, max_length=128)


class AdminUserInviteResponse(BaseModel):
    status: str
    user_id: str
    email: str
    setup_url: str
    expires_at: datetime
    email_delivery_status: str
    email_delivery_detail: str | None = None
    email_delivery_error: str | None = None


class AdminUserRoleAssign(BaseModel):
    role_id: str
    organization_id: str | None = None


class AdminRolePermissionAssign(BaseModel):
    permission_id: str


class AdminOrganizationItem(BaseModel):
    id: str
    inn: str
    kpp: str | None = None
    ogrn: str | None = None
    name: str
    legal_address: str | None = None
    actual_address: str | None = None
    document_issuer_name: str | None = None
    document_signer_position: str | None = None
    document_signer_name: str | None = None
    document_basis: str | None = None
    document_place: str | None = None


class AdminOrganizationDetail(AdminOrganizationItem):
    created_at: datetime
    updated_at: datetime


class AdminOrganizationCreate(BaseModel):
    inn: str = Field(min_length=10, max_length=12)
    kpp: str | None = Field(default=None, max_length=9)
    ogrn: str | None = Field(default=None, max_length=15)
    name: str = Field(min_length=1, max_length=512)
    legal_address: str | None = Field(default=None, max_length=1024)
    actual_address: str | None = Field(default=None, max_length=1024)
    document_issuer_name: str | None = Field(default=None, max_length=512)
    document_signer_position: str | None = Field(default=None, max_length=255)
    document_signer_name: str | None = Field(default=None, max_length=255)
    document_basis: str | None = Field(default=None, max_length=1024)
    document_place: str | None = Field(default=None, max_length=255)


class AdminOrganizationUpdate(BaseModel):
    inn: str | None = Field(default=None, min_length=10, max_length=12)
    kpp: str | None = Field(default=None, max_length=9)
    ogrn: str | None = Field(default=None, max_length=15)
    name: str | None = Field(default=None, min_length=1, max_length=512)
    legal_address: str | None = Field(default=None, max_length=1024)
    actual_address: str | None = Field(default=None, max_length=1024)
    document_issuer_name: str | None = Field(default=None, max_length=512)
    document_signer_position: str | None = Field(default=None, max_length=255)
    document_signer_name: str | None = Field(default=None, max_length=255)
    document_basis: str | None = Field(default=None, max_length=1024)
    document_place: str | None = Field(default=None, max_length=255)


class AdminAuditEventItem(BaseModel):
    id: str
    action: str
    actor_user_id: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    payload: dict
    created_at: datetime


class AdminDashboardSummary(BaseModel):
    users_total: int
    users_inactive: int
    organizations_total: int
    groups_total: int
    groups_inactive: int
    courses_total: int
    courses_inactive: int
    enrollments_total: int
    enrollments_assigned: int
    enrollments_active: int
    enrollments_completed: int
    enrollments_action_required: int
    documents_total: int
    documents_available: int
    documents_draft: int
    documents_revoked: int
    documents_action_required: int
    roles_total: int
    permissions_total: int
    audit_events_total: int


class AdminWorklistDocumentsSummary(BaseModel):
    total: int
    available: int
    draft: int
    revoked: int
    action_required: int


class AdminWorklistEnrollmentsSummary(BaseModel):
    total: int
    assigned: int
    active: int
    completed: int
    cancelled: int
    action_required: int


class AdminWorklistSummary(BaseModel):
    documents: AdminWorklistDocumentsSummary
    enrollments: AdminWorklistEnrollmentsSummary


class AdminDocumentItem(BaseModel):
    id: str
    document_number: str
    document_series: str | None = None
    issued_at: date | None = None
    registration_number: str | None = None
    verification_code: str
    document_type: str
    title: str
    status: str
    revoked_at: datetime | None = None
    revoked_by_user_id: str | None = None
    revoked_by_user_email: str | None = None
    revoked_by_user_full_name: str | None = None
    revocation_reason: str | None = None
    user_id: str
    user_email: str
    user_full_name: str | None = None
    course_id: str | None = None
    course_title: str | None = None
    enrollment_id: str | None = None
    enrollment_status: str | None = None
    organization_id: str | None = None
    organization_name: str | None = None
    learning_group_id: str | None = None
    learning_group_name: str | None = None
    file_available: bool = False
    generated_at: datetime | None = None
    generated_by_user_id: str | None = None
    generated_by_user_email: str | None = None
    generated_by_user_full_name: str | None = None
    generation_source: str | None = None
    generation_template_version: str | None = None
    created_at: datetime
    updated_at: datetime


class AdminDocumentGenerationEventItem(BaseModel):
    id: str
    document_id: str
    storage_path: str
    source: str
    template_version: str | None = None
    generated_at: datetime
    generated_by_user_id: str | None = None
    generated_by_user_email: str | None = None
    generated_by_user_full_name: str | None = None
    created_at: datetime


class AdminMintrudLearnProgramItem(BaseModel):
    id: str
    learn_program_id: int
    code: str
    title: str
    schema_version: str
    is_active: bool


class AdminCourseMintrudLearnProgramUpdate(BaseModel):
    mintrud_learn_program_ids: list[str] = Field(
        default_factory=list,
        max_length=100,
    )


class AdminCourseItem(BaseModel):
    id: str
    slug: str
    title: str
    description: str | None = None
    hours: int | None = None
    format: str | None = None
    document_type: str | None = None
    direction: str | None = None
    regulatory_program_type: str
    frdo_requirement_mode: str
    mintrud_requirement_mode: str
    cover_image_url: str | None = None
    is_public: bool
    is_active: bool


class AdminCourseDetail(AdminCourseItem):
    created_at: datetime
    updated_at: datetime


class AdminCourseModuleItem(BaseModel):
    id: str
    course_id: str
    title: str
    description: str | None = None
    position: int
    is_active: bool


class AdminCourseModuleDetail(AdminCourseModuleItem):
    created_at: datetime
    updated_at: datetime


class AdminCourseModuleCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2048)
    position: int = Field(ge=1, le=10000)
    is_active: bool = True


class AdminCourseModuleUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2048)
    position: int | None = Field(default=None, ge=1, le=10000)
    is_active: bool | None = None

class AdminCourseLessonItem(BaseModel):
    id: str
    module_id: str
    title: str
    description: str | None = None
    content_type: str
    content_url: str | None = None
    content_text: str | None = None
    editor_mode: str = "legacy"
    status: str = "published"
    published_version_id: str | None = None
    position: int
    is_required: bool
    is_active: bool
    blocks_count: int = 0
    active_blocks_count: int = 0
    problem_blocks_count: int = 0
    is_content_ready: bool = False
    readiness_status: str = "empty"
    readiness_issues: list[str] = Field(default_factory=list)


class AdminCourseLessonDetail(AdminCourseLessonItem):
    created_at: datetime
    updated_at: datetime


class AdminCourseLessonCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2048)
    content_type: str = Field(default="text", min_length=1, max_length=32)
    content_url: str | None = Field(default=None, max_length=2048)
    content_text: str | None = None
    editor_mode: str = Field(default="legacy", min_length=1, max_length=32)
    status: str = Field(default="published", min_length=1, max_length=32)
    published_version_id: str | None = Field(default=None, max_length=36)
    position: int = Field(ge=1, le=10000)
    is_required: bool = True
    is_active: bool = True


class AdminCourseLessonUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2048)
    content_type: str | None = Field(default=None, min_length=1, max_length=32)
    content_url: str | None = Field(default=None, max_length=2048)
    content_text: str | None = None
    editor_mode: str | None = Field(default=None, min_length=1, max_length=32)
    status: str | None = Field(default=None, min_length=1, max_length=32)
    published_version_id: str | None = Field(default=None, max_length=36)
    position: int | None = Field(default=None, ge=1, le=10000)
    is_required: bool | None = None
    is_active: bool | None = None


class AdminLessonBlockItem(BaseModel):
    id: str
    lesson_id: str
    block_type: str
    position: int
    title: str | None = None
    content_json: dict[str, Any]
    settings_json: dict[str, Any]
    is_required: bool
    is_active: bool


class AdminLessonBlockDetail(AdminLessonBlockItem):
    created_at: datetime
    updated_at: datetime


class AdminLessonBlockCreate(BaseModel):
    block_type: str = Field(min_length=1, max_length=32)
    position: int = Field(ge=1, le=10000)
    title: str | None = Field(default=None, max_length=255)
    content_json: dict[str, Any] = Field(default_factory=dict)
    settings_json: dict[str, Any] = Field(default_factory=dict)
    is_required: bool = False
    is_active: bool = True


class AdminLessonBlockUpdate(BaseModel):
    block_type: str | None = Field(default=None, min_length=1, max_length=32)
    position: int | None = Field(default=None, ge=1, le=10000)
    title: str | None = Field(default=None, max_length=255)
    content_json: dict[str, Any] | None = None
    settings_json: dict[str, Any] | None = None
    is_required: bool | None = None
    is_active: bool | None = None


class AdminLessonBlockReorderItem(BaseModel):
    id: str
    position: int = Field(ge=1, le=10000)


class AdminLessonBlockReorder(BaseModel):
    blocks: list[AdminLessonBlockReorderItem] = Field(min_length=1)


class AdminCourseCreate(BaseModel):
    slug: str = Field(min_length=1, max_length=255)
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2048)
    hours: int | None = Field(default=None, ge=1, le=10000)
    format: str | None = Field(default=None, max_length=64)
    document_type: str | None = Field(default=None, max_length=128)
    direction: str | None = Field(default=None, max_length=128)
    regulatory_program_type: str = Field(
        default="unspecified",
        min_length=1,
        max_length=64,
    )
    frdo_requirement_mode: str = Field(
        default="auto",
        min_length=1,
        max_length=32,
    )
    mintrud_requirement_mode: str = Field(
        default="auto",
        min_length=1,
        max_length=32,
    )
    is_public: bool = False
    is_active: bool = True


class AdminCourseUpdate(BaseModel):
    slug: str | None = Field(default=None, min_length=1, max_length=255)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2048)
    hours: int | None = Field(default=None, ge=1, le=10000)
    format: str | None = Field(default=None, max_length=64)
    document_type: str | None = Field(default=None, max_length=128)
    direction: str | None = Field(default=None, max_length=128)
    regulatory_program_type: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
    )
    frdo_requirement_mode: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
    )
    mintrud_requirement_mode: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
    )
    is_public: bool | None = None
    is_active: bool | None = None


class AdminEnrollmentItem(BaseModel):
    id: str
    user_id: str
    user_email: str
    user_full_name: str | None = None
    course_id: str
    course_slug: str
    course_title: str
    organization_id: str | None = None
    organization_name: str | None = None
    learning_group_id: str | None = None
    learning_group_name: str | None = None
    status: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AdminEnrollmentQuizAttemptItem(BaseModel):
    id: str
    enrollment_id: str
    user_id: str
    user_email: str
    user_full_name: str | None = None
    course_id: str
    course_slug: str
    course_title: str
    lesson_id: str
    lesson_title: str
    block_id: str
    block_title: str | None = None
    block_type: str
    attempt_number: int
    status: str
    passed: bool
    earned_points: float = 0
    total_points: float = 0
    percent: int = 0
    correct_count: int = 0
    question_count: int = 0
    pass_score_percent: int = 0
    answers_json: dict[str, Any] = Field(default_factory=dict)
    result_json: dict[str, Any] = Field(default_factory=dict)
    question_results: list[dict[str, Any]] = Field(default_factory=list)
    submitted_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AdminEnrollmentAssignmentSubmissionItem(BaseModel):
    id: str
    enrollment_id: str
    user_id: str
    user_email: str
    user_full_name: str | None = None
    course_id: str
    course_slug: str
    course_title: str
    lesson_id: str
    lesson_title: str
    block_id: str
    block_title: str | None = None
    block_type: str
    block_content_json: dict[str, Any] = Field(default_factory=dict)
    review_mode: str = "self_check"
    status: str
    answer_text: str | None = None
    attachments_json: dict[str, Any] = Field(default_factory=dict)
    score: float | None = None
    max_score: float | None = None
    review_comment: str | None = None
    reviewed_by_user_id: str | None = None
    reviewed_by_user_email: str | None = None
    reviewed_by_user_full_name: str | None = None
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AdminAssignmentSubmissionReview(BaseModel):
    status: str = Field(min_length=1, max_length=32)
    score: float | None = Field(default=None, ge=0)
    max_score: float | None = Field(default=None, ge=0)
    review_comment: str | None = Field(default=None, max_length=5000)


class AdminEnrollmentCreate(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)
    course_id: str = Field(min_length=1, max_length=64)
    organization_id: str | None = Field(default=None, max_length=64)
    learning_group_id: str | None = Field(default=None, max_length=64)
    status: str = Field(default="assigned", max_length=32)
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AdminEnrollmentGroupCreate(BaseModel):
    learning_group_id: str = Field(min_length=1, max_length=64)
    course_id: str = Field(min_length=1, max_length=64)
    status: str = Field(default="assigned", max_length=32)
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AdminEnrollmentBulkSkippedItem(BaseModel):
    user_id: str
    user_email: str
    user_full_name: str | None = None
    reason: str
    existing_enrollment_id: str | None = None


class AdminEnrollmentBulkCreateResult(BaseModel):
    status: str
    learning_group_id: str
    course_id: str
    organization_id: str
    created_count: int
    skipped_count: int
    created: list[AdminEnrollmentItem] = Field(default_factory=list)
    skipped: list[AdminEnrollmentBulkSkippedItem] = Field(default_factory=list)


class AdminEnrollmentUpdate(BaseModel):
    organization_id: str | None = Field(default=None, max_length=64)
    learning_group_id: str | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, max_length=32)
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AdminLearnerImportRowItem(BaseModel):
    id: str
    row_number: int
    status: str
    raw_data_json: dict[str, Any] = Field(
        default_factory=dict
    )
    normalized_data_json: dict[str, Any] = Field(
        default_factory=dict
    )
    validation_errors_json: list[str] = Field(
        default_factory=list
    )
    error_summary: str | None = None
    user_id: str | None = None
    learner_profile_id: str | None = None
    enrollment_id: str | None = None
    classification: str | None = None
    account_state: str | None = None
    user_action: str | None = None
    profile_action: str | None = None
    enrollment_action: str | None = None
    notification_action: str | None = None
    email_delivery_status: str | None = None
    email_delivery_detail: str | None = None
    email_delivery_error: str | None = None
    created_at: datetime
    updated_at: datetime


class AdminLearnerImportInvitationItem(BaseModel):
    row_id: str
    row_number: int
    user_id: str
    email: str
    setup_url: str
    expires_at: datetime
    email_delivery_status: str
    email_delivery_detail: str | None = None
    email_delivery_error: str | None = None

class AdminLearnerImportCourseNotificationItem(
    BaseModel
):
    row_id: str
    row_number: int
    user_id: str
    email: str
    course_id: str
    course_title: str
    email_delivery_status: str
    email_delivery_detail: str | None = None
    email_delivery_error: str | None = None



class AdminLearnerImportBatchItem(BaseModel):
    id: str
    import_type: str
    source_filename: str | None = None
    source_content_type: str | None = None
    source_digest: str | None = None
    status: str
    organization_id: str | None = None
    learning_group_id: str | None = None
    course_id: str | None = None
    total_rows: int
    valid_rows: int
    invalid_rows: int
    created_users_count: int
    updated_users_count: int
    created_profiles_count: int
    updated_profiles_count: int
    created_enrollments_count: int
    uploaded_by_user_id: str | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime



class AdminLearnerImportPreflightRowItem(BaseModel):
    row_id: str
    row_number: int
    email: str
    classification: str
    account_state: str
    user_id: str | None = None
    learner_profile_id: str | None = None
    enrollment_id: str | None = None
    user_action: str
    profile_action: str
    enrollment_action: str
    notification_action: str
    error_code: str | None = None
    error_message: str | None = None


class AdminLearnerImportPreflightItem(BaseModel):
    total_rows: int
    valid_rows: int
    invalid_rows: int
    new_users_count: int
    existing_inactive_users_count: int
    existing_active_users_count: int
    existing_enrollments_count: int
    identity_conflicts_count: int
    invalid_rows_count: int
    new_profiles_count: int
    updated_profiles_count: int
    new_enrollments_count: int
    password_setup_invitations_count: int
    new_course_notifications_count: int
    rows: list[
        AdminLearnerImportPreflightRowItem
    ] = Field(default_factory=list)


class AdminLearnerImportBatchDetail(BaseModel):
    id: str
    import_type: str
    source_filename: str | None = None
    source_content_type: str | None = None
    source_digest: str | None = None
    status: str
    organization_id: str | None = None
    learning_group_id: str | None = None
    course_id: str | None = None
    total_rows: int
    valid_rows: int
    invalid_rows: int
    created_users_count: int
    updated_users_count: int
    created_profiles_count: int
    updated_profiles_count: int
    created_enrollments_count: int
    uploaded_by_user_id: str | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime
    rows: list[
        AdminLearnerImportRowItem
    ] = Field(default_factory=list)
    invitations: list[
        AdminLearnerImportInvitationItem
    ] = Field(default_factory=list)
    course_notifications: list[
        AdminLearnerImportCourseNotificationItem
    ] = Field(default_factory=list)
    preflight: (
        AdminLearnerImportPreflightItem | None
    ) = None


class AdminRegistryReadinessIssue(BaseModel):
    code: str
    field: str | None = None
    message: str


class AdminMintrudSubmissionBatchCreate(BaseModel):
    obligation_ids: list[str] = Field(
        min_length=1,
        max_length=5000,
    )


class AdminMintrudSubmissionBatchItem(BaseModel):
    id: str
    registry: str
    status: str

    artifact_kind: str
    transport: str
    schema_version: str

    obligation_count: int
    record_count: int

    has_artifact: bool = False
    artifact_sha256: str

    generated_by_user_id: str | None = None
    generated_at: datetime

    imported_by_user_id: str | None = None
    imported_at: datetime | None = None

    submitted_by_user_id: str | None = None
    submitted_at: datetime | None = None

    external_reference: str | None = None

    reconciled_by_user_id: str | None = None
    reconciled_at: datetime | None = None

    created_at: datetime
    updated_at: datetime


class AdminMintrudSubmissionBatchMarkSubmitted(
    BaseModel
):
    external_reference: str | None = Field(
        default=None,
        max_length=255,
    )




class AdminMintrudSubmissionBatchResultItemUpdate(
    BaseModel
):
    obligation_id: str
    result_status: str
    external_id: str | None = Field(
        default=None,
        max_length=255,
    )
    errors: list[str] = Field(
        default_factory=list
    )


class AdminMintrudSubmissionBatchResultUpdate(
    BaseModel
):
    items: list[
        AdminMintrudSubmissionBatchResultItemUpdate
    ] = Field(
        min_length=1,
        max_length=5000,
    )


class AdminMintrudSubmissionBatchResultItem(
    BaseModel
):
    id: str
    obligation_id: str
    position: int
    record_count: int

    result_status: str | None = None

    errors_json: list[str] = Field(
        default_factory=list
    )

    external_id: str | None = None

    result_recorded_by_user_id: str | None = None
    result_recorded_at: datetime | None = None


class AdminMintrudSubmissionBatchDetail(
    AdminMintrudSubmissionBatchItem
):
    items: list[
        AdminMintrudSubmissionBatchResultItem
    ] = Field(
        default_factory=list
    )

class AdminRegistrySubmissionAttemptItem(BaseModel):
    id: str
    obligation_id: str
    attempt_no: int

    artifact_kind: str
    transport: str
    schema_version: str | None = None

    snapshot_json: dict[str, Any] = Field(
        default_factory=dict
    )

    has_artifact: bool = False
    artifact_sha256: str | None = None

    generated_by_user_id: str | None = None
    generated_at: datetime | None = None

    submitted_by_user_id: str | None = None
    submitted_at: datetime | None = None

    external_reference: str | None = None
    result_status: str | None = None

    errors_json: list[str] = Field(
        default_factory=list
    )

    created_at: datetime
    updated_at: datetime


class AdminRegistrySubmissionMarkSubmitted(
    BaseModel
):
    external_reference: str | None = None


class AdminRegistrySubmissionResultUpdate(
    BaseModel
):
    result_status: str
    external_id: str | None = None
    errors: list[str] = Field(
        default_factory=list
    )


class AdminRegistryObligationItem(BaseModel):
    id: str
    registry: str
    status: str
    enrollment_id: str
    document_id: str | None = None

    rule_code: str | None = None
    rule_version: str | None = None
    requirement_reason: str | None = None
    readiness_errors: list[
        dict[str, str | None]
    ] = Field(default_factory=list)

    due_at: datetime | None = None

    approved_by_user_id: str | None = None
    approved_at: datetime | None = None
    submitted_at: datetime | None = None
    accepted_at: datetime | None = None
    external_id: str | None = None
    last_error: str | None = None

    user_id: str
    user_email: str
    user_full_name: str | None = None

    course_id: str
    course_title: str
    regulatory_program_type: str

    organization_id: str | None = None
    organization_name: str | None = None

    enrollment_completed_at: datetime | None = None

    document_number: str | None = None
    document_type: str | None = None
    document_status: str | None = None

    created_at: datetime
    updated_at: datetime

class AdminFrdoRegistryContext(BaseModel):
    id: str
    obligation_id: str

    document_status: str | None = None
    loss_confirmation: str | None = None
    exchange_confirmation: str | None = None
    destruction_confirmation: str | None = None
    study_form: str | None = None
    funding_source: str | None = None
    education_delivery_form: str | None = None

    po_document_type: str | None = None
    po_program_type: str | None = None
    po_profession: str | None = None
    po_qualification: str | None = None

    dpo_professional_activity_area: str | None = None
    dpo_enlarged_specialty_group: str | None = None
    dpo_qualification: str | None = None

    prior_education_snapshot_json: dict | None = None
    original_document_snapshot_json: dict | None = None

    created_at: datetime
    updated_at: datetime


class AdminFrdoRegistryContextUpdate(BaseModel):
    document_status: str | None = None
    loss_confirmation: str | None = None
    exchange_confirmation: str | None = None
    destruction_confirmation: str | None = None
    study_form: str | None = None
    funding_source: str | None = None
    education_delivery_form: str | None = None

    po_document_type: str | None = None
    po_program_type: str | None = None
    po_profession: str | None = None
    po_qualification: str | None = None

    dpo_professional_activity_area: str | None = None
    dpo_enlarged_specialty_group: str | None = None
    dpo_qualification: str | None = None

    prior_education_snapshot_json: dict | None = None
    original_document_snapshot_json: dict | None = None


class AdminFrdoPoClassifierCatalog(BaseModel):
    mapping_version: str
    classifiers: dict[str, list[str]] = Field(
        default_factory=dict
    )
    profession_count: int


class AdminFrdoPoProfessionSearchResult(BaseModel):
    mapping_version: str
    query: str
    total: int
    values: list[str] = Field(
        default_factory=list
    )


class AdminFrdoObligationItem(
    AdminRegistryObligationItem
):
    frdo_context: (
        AdminFrdoRegistryContext | None
    ) = None


class AdminFrdoObligationValidationResult(BaseModel):
    is_ready: bool
    issues: list[
        AdminRegistryReadinessIssue
    ] = Field(default_factory=list)
    obligation: AdminFrdoObligationItem

class AdminMintrudRegistryContext(BaseModel):
    id: str
    obligation_id: str

    reporting_scenario: str | None = None
    profession_or_position: str | None = None

    employer_name: str | None = None
    employer_inn: str | None = None

    knowledge_check_result: str | None = None
    knowledge_check_date: date | None = None
    protocol_number: str | None = None

    created_at: datetime
    updated_at: datetime


class AdminMintrudRegistryContextUpdate(BaseModel):
    reporting_scenario: str | None = None
    profession_or_position: str | None = None

    employer_name: str | None = None
    employer_inn: str | None = None

    knowledge_check_result: str | None = None
    knowledge_check_date: date | None = None

    protocol_number: str | None = None


class AdminMintrudObligationItem(
    AdminRegistryObligationItem
):
    mintrud_context: (
        AdminMintrudRegistryContext | None
    ) = None


class AdminMintrudObligationValidationResult(BaseModel):
    is_ready: bool
    issues: list[
        AdminRegistryReadinessIssue
    ] = Field(default_factory=list)

    obligation: AdminMintrudObligationItem


class AdminFrdoSubmissionBatchCreate(BaseModel):
    obligation_ids: list[str] = Field(
        min_length=1,
        max_length=1001,
    )


class AdminFrdoSubmissionBatchItem(BaseModel):
    id: str
    registry: str
    status: str

    artifact_kind: str
    transport: str
    schema_version: str

    obligation_count: int
    record_count: int

    has_artifact: bool = False
    artifact_sha256: str

    generated_by_user_id: str | None = None
    generated_at: datetime

    submitted_by_user_id: str | None = None
    submitted_at: datetime | None = None
    external_reference: str | None = None

    reconciled_by_user_id: str | None = None
    reconciled_at: datetime | None = None

    created_at: datetime
    updated_at: datetime


class AdminFrdoSubmissionBatchDetailItem(BaseModel):
    id: str
    obligation_id: str
    position: int
    record_count: int
    approval_snapshot_json: dict[str, Any]
    approval_fingerprint: str
    result_status: str | None = None
    errors_json: list[str] = Field(default_factory=list)
    external_id: str | None = None
    result_recorded_by_user_id: str | None = None
    result_recorded_at: datetime | None = None


class AdminFrdoSubmissionBatchDetail(
    AdminFrdoSubmissionBatchItem
):
    items: list[AdminFrdoSubmissionBatchDetailItem] = Field(
        default_factory=list
    )


class AdminFrdoSubmissionBatchMarkSubmitted(BaseModel):
    external_reference: str | None = Field(
        default=None,
        max_length=255,
    )

class AdminFrdoSubmissionBatchResultItemUpdate(BaseModel):
    obligation_id: str
    result_status: str
    external_id: str | None = Field(
        default=None,
        max_length=255,
    )
    errors: list[str] = Field(default_factory=list)


class AdminFrdoSubmissionBatchResultUpdate(BaseModel):
    source_description: str = Field(
        min_length=3,
        max_length=512,
    )
    source_reference: str | None = Field(
        default=None,
        max_length=255,
    )
    items: list[AdminFrdoSubmissionBatchResultItemUpdate] = Field(
        min_length=1,
        max_length=1001,
    )
