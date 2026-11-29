from app.models.assignment_submission import AssignmentSubmission
from app.models.audit_event import AuditEvent
from app.models.course import Course
from app.models.course_module import CourseModule
from app.models.course_lesson import CourseLesson
from app.models.document_generation_event import DocumentGenerationEvent
from app.models.document_record import DocumentRecord
from app.models.enrollment import Enrollment
from app.models.enrollment_employment_details import EnrollmentEmploymentDetails
from app.models.frdo_registry_context import FrdoRegistryContext
from app.models.import_batch import ImportBatch, ImportRow
from app.models.learning_group import LearningGroup
from app.models.learner_profile import LearnerProfile
from app.models.mintrud_registry_context import MintrudRegistryContext
from app.models.mintrud_learn_program import (
    CourseMintrudLearnProgram,
    MintrudLearnProgram,
)
from app.models.lesson_block import LessonBlock
from app.models.organization import Organization
from app.models.registry_applicability import (
    RegistryApplicabilityEvent,
    RegistryApplicabilityRecord,
)
from app.models.registry_obligation import (
    RegistryObligation,
    RegistrySubmissionAttempt,
)
from app.models.registry_submission_batch import (
    RegistrySubmissionBatch,
    RegistrySubmissionBatchItem,
)
from app.models.role import Permission, Role, RolePermission, UserRole
from app.models.user import User
from app.models.user_password_token import UserPasswordToken

__all__ = [
    "AssignmentSubmission",
    "AuditEvent",
    "Course",
    "LessonBlock",
    "CourseLesson",
    "CourseModule",
    "DocumentGenerationEvent",
    "DocumentRecord",
    "Enrollment",
    "EnrollmentEmploymentDetails",
    "FrdoRegistryContext",
    "ImportBatch",
    "ImportRow",
    "LearningGroup",
    "LearnerProfile",
    "MintrudRegistryContext",
    "MintrudLearnProgram",
    "CourseMintrudLearnProgram",
    "Organization",
    "RegistryApplicabilityEvent",
    "RegistryApplicabilityRecord",
    "RegistryObligation",
    "RegistrySubmissionAttempt",
    "RegistrySubmissionBatch",
    "RegistrySubmissionBatchItem",
    "Permission",
    "Role",
    "RolePermission",
    "User",
    "UserPasswordToken",
    "UserRole",
]


# M4P9: register qualified competition and receipt models.
from app.models.competition import Competition, CompetitionApplication
from app.models.competition_material import CompetitionMaterial, CompetitionMaterialVersion, CompetitionSubmissionMaterial
from app.models.competition_audit import CompetitionApplicationConsent, CompetitionApplicationEvent
from app.models.competition_consent_revision import CompetitionConsentRevision
import app.models.mintrud_external_registration as _mintrud_external_registration
