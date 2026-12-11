"""Pure validation; no legal approval is inferred from database metadata."""
from hashlib import sha256
from app.services.competition_application_rules import CompetitionValidationError

MAX_CONSENT_CONTENT_BYTES = 256 * 1024
ALLOWED_CONSENT_CONTENT_TYPE = "text/plain"

ACCEPTANCE_METHOD = "authenticated_explicit_confirmation"


def validate_presentable_revision(competition, revision, *, now, approved):
    if revision is None or not competition.active_consent_revision_id:
        raise CompetitionValidationError("consent.no_active_revision")
    if (revision.id != competition.active_consent_revision_id
            or revision.competition_id != competition.id):
        raise CompetitionValidationError("consent.revision_mismatch")
    if not approved:
        raise CompetitionValidationError("consent.approval_unavailable")
    if revision.revoked_at is not None:
        raise CompetitionValidationError("consent.revision_revoked")
    if (revision.effective_at is None or revision.effective_at.tzinfo is None
            or revision.effective_at > now):
        raise CompetitionValidationError("consent.not_effective")
    if not isinstance(revision.content, bytes) or not revision.content:
        raise CompetitionValidationError("consent.content_unavailable")
    if revision.content_type != ALLOWED_CONSENT_CONTENT_TYPE:
        raise CompetitionValidationError("consent.unsupported_format")
    if len(revision.content) > MAX_CONSENT_CONTENT_BYTES:
        raise CompetitionValidationError("consent.content_too_large")
    try:
        revision.content.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise CompetitionValidationError("consent.invalid_utf8") from exc
    if sha256(revision.content).hexdigest() != revision.content_sha256:
        raise CompetitionValidationError("consent.content_integrity")


def validate_existing_acceptance(consent, application, revision, user, *, now):
    if (consent.application_id != application.id
            or consent.actor_user_id != user.id
            or consent.competition_id != application.competition_id
            or consent.revision_id != revision.id
            or consent.consent_version != revision.version
            or consent.consent_text_sha256 != revision.content_sha256
            or consent.acceptance_method != ACCEPTANCE_METHOD
            or consent.consented_at is None
            or consent.consented_at.tzinfo is None
            or consent.consented_at > now):
        raise CompetitionValidationError("consent.invalid_acceptance")


def validate_acceptance_audit(event, consent):
    # Competition is bound through the validated consent/application/revision FKs;
    # CompetitionApplicationEvent intentionally has no competition_id column.
    if (event is None or event.consent_id != consent.id
            or event.application_id != consent.application_id
            or event.actor_user_id != consent.actor_user_id
            or event.revision_id != consent.revision_id
            or event.event_type != "consent_accepted"
            or event.created_at != consent.consented_at
            or event.previous_status != "draft" or event.new_status != "draft"):
        raise CompetitionValidationError("consent.evidence_inconsistent")
