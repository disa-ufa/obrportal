"""Versioned contest package contract.

Source-only local candidate. Not an active upload or submission
authorization policy. Real content validation, security scanning,
persistence and role checks are implemented separately.
"""

from dataclasses import dataclass
from hashlib import sha256
import json
import unicodedata


POLICY_ID = "distant-teacher-package-v1"
COMPETITION_SLUG = "distant-teacher"

MATERIAL_TYPE = "contest-package-v1"

MIB = 1024 * 1024

# Never activate this candidate by a request-controlled flag.
PUBLICATION_MODE = "local_candidate"
UPLOAD_ENABLED = False
SUBMISSION_ENABLED = False

VIDEO_MAX_DURATION_SECONDS = 180
VIDEO_MIN_WIDTH = 1920
VIDEO_MIN_HEIGHT = 1080
VIDEO_MIN_FPS = 25
VIDEO_ASPECT_RATIO = (16, 9)

PRESENTATION_MAX_PAGES = 7

PROFILE_MAX_PHOTOS = 3

# The source document defines a maximum, not a minimum.
PROFILE_MIN_PHOTOS = None

PROFILE_SECTIONS = (
    "general",
    "employment",
    "education",
    "social_activity",
    "publication",
    "contacts",
    "photos",
)

PROFILE_PUBLICATION_LINK_FIELDS = (
    "video_organization_url",
    "video_vk_url",
)

INTERACTIVE_LINK_FIELD = "exercise_url"


class PackagePolicyError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class FileRule:
    slot: str
    position: str
    formats: tuple
    max_bytes: int
    required: bool
    expert_visible: bool
    preview: str


@dataclass(frozen=True)
class Position:
    key: str
    title: str
    group: str
    input_kind: str
    appendix: int | None
    required: bool = True


POSITIONS = (
    Position(
        "application_form",
        "Заявка на участие",
        "documents", "signed_file", 1
    ),
    Position(
        "personal_data_consent",
        "Согласие на обработку персональных данных",
        "documents", "signed_file", 2
    ),
    Position(
        "nomination_protocol",
        "Выписка из протокола",
        "documents", "signed_file", 3
    ),
    Position(
        "participant_profile",
        "Информационная карта",
        "documents", "structured_form", 4
    ),
    Position(
        "video_profile",
        "Медиавизитка",
        "works", "video", 5
    ),
    Position(
        "lesson_plan",
        "Сценарий открытого урока",
        "works", "document", None
    ),
    Position(
        "presentation",
        "Презентация",
        "works", "pdf", None
    ),
    Position(
        "interactive_element",
        "Интерактивный элемент",
        "works", "url_and_file", None
    ),
    Position(
        "poster",
        "Информационный плакат",
        "works", "image", None
    ),
)


PDF = (
    (".pdf", "application/pdf"),
)

WORD = (
    (".doc", "application/msword"),
    (
        ".docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
)

IMAGES = (
    (".png", "image/png"),
    (".jpg", "image/jpeg"),
    (".jpeg", "image/jpeg"),
)

MP4 = (
    (".mp4", "video/mp4"),
)


FILE_RULES = (
    FileRule(
        "application_form",
        "application_form",
        PDF, 20 * MIB, True, False, "pdf"
    ),
    FileRule(
        "personal_data_consent",
        "personal_data_consent",
        PDF, 20 * MIB, True, False, "pdf"
    ),
    FileRule(
        "nomination_protocol",
        "nomination_protocol",
        PDF, 20 * MIB, True, False, "pdf"
    ),
    FileRule(
        "video_profile",
        "video_profile",
        MP4, 500 * MIB, True, True, "video"
    ),
    FileRule(
        "lesson_plan",
        "lesson_plan",
        WORD, 50 * MIB, True, True, "converted_pdf"
    ),
    FileRule(
        "presentation",
        "presentation",
        PDF, 50 * MIB, True, True, "pdf"
    ),
    FileRule(
        "interactive_instruction",
        "interactive_element",
        PDF, 20 * MIB, True, True, "pdf"
    ),
    FileRule(
        "poster",
        "poster",
        IMAGES, 20 * MIB, True, True, "image"
    ),
    *(
        FileRule(
            f"profile_photo_{index}",
            "participant_profile",
            IMAGES, 10 * MIB, False, False, "image"
        )
        for index in range(1, PROFILE_MAX_PHOTOS + 1)
    ),
)

REQUIRED_FILE_SLOTS = frozenset(
    rule.slot for rule in FILE_RULES if rule.required
)

MAX_CURRENT_FILE_BYTES = sum(
    rule.max_bytes for rule in FILE_RULES
)


def get_file_rule(slot):
    if not isinstance(slot, str):
        raise PackagePolicyError("package.invalid_slot")

    for rule in FILE_RULES:
        if rule.slot == slot:
            return rule

    raise PackagePolicyError("package.unknown_slot")


def check_package_identity(
    *,
    competition_slug,
    policy_id,
    material_type,
):
    if competition_slug != COMPETITION_SLUG:
        raise PackagePolicyError("package.competition_mismatch")

    if policy_id != POLICY_ID:
        raise PackagePolicyError("package.policy_mismatch")

    if material_type != MATERIAL_TYPE:
        raise PackagePolicyError("package.material_type_mismatch")


def filename_extension(filename):
    if not isinstance(filename, str):
        raise PackagePolicyError("package.invalid_filename")

    if (
        not filename
        or len(filename) > 255
        or filename != filename.strip()
        or filename.startswith(".")
        or filename.endswith(".")
        or ".." in filename
        or any(c in filename for c in '/\\:<>|?*"')
        or any(
            unicodedata.category(c).startswith("C")
            for c in filename
        )
    ):
        raise PackagePolicyError("package.invalid_filename")

    if "." not in filename:
        raise PackagePolicyError("package.extension_required")

    return "." + filename.rsplit(".", 1)[1].lower()


def expected_content_type(slot, filename):
    rule = get_file_rule(slot)
    extension = filename_extension(filename)

    for suffix, media_type in rule.formats:
        if suffix == extension:
            return media_type

    raise PackagePolicyError("package.extension_not_allowed")


def validate_upload_metadata(
    *,
    slot,
    filename,
    size_bytes,
    declared_content_type,
):
    """Metadata preflight only. Does not verify actual bytes."""

    rule = get_file_rule(slot)
    expected_type = expected_content_type(slot, filename)

    if type(size_bytes) is not int or size_bytes <= 0:
        raise PackagePolicyError("package.invalid_file_size")

    if size_bytes > rule.max_bytes:
        raise PackagePolicyError("package.file_too_large")

    if not isinstance(declared_content_type, str):
        raise PackagePolicyError("package.invalid_content_type")

    declared = declared_content_type.strip().lower()

    # Some browsers do not identify Office/video MIME correctly.
    # Actual content must still be detected and validated later.
    if declared not in (
        "",
        "application/octet-stream",
        expected_type,
    ):
        raise PackagePolicyError("package.content_type_mismatch")

    return rule


def validate_detected_type(
    *,
    slot,
    filename,
    detected_content_type,
):
    """Compare trusted detector result with the allowed format.

    This function is NOT a detector or a malware scanner.
    """

    expected = expected_content_type(slot, filename)

    if detected_content_type != expected:
        raise PackagePolicyError("package.detected_type_mismatch")

    return get_file_rule(slot)


def missing_required_file_slots(verified_slots):
    """File-only projection, not full submission readiness.

    Input must originate from server-verified ready versions.
    A client-provided list is not trusted evidence.
    """

    if not isinstance(
        verified_slots, (list, tuple, set, frozenset)
    ):
        raise PackagePolicyError("package.invalid_verified_slots")

    seen = set()

    for slot in verified_slots:
        get_file_rule(slot)

        if slot in seen:
            raise PackagePolicyError("package.duplicate_slot")

        seen.add(slot)

    return tuple(
        rule.slot for rule in FILE_RULES
        if rule.required and rule.slot not in seen
    )


def policy_view():
    """Return a fresh JSON-compatible contract."""

    return {
        "policy_id": POLICY_ID,
        "competition_slug": COMPETITION_SLUG,
        "publication_mode": PUBLICATION_MODE,
        "material_type": MATERIAL_TYPE,
        "upload_enabled": UPLOAD_ENABLED,
        "submission_enabled": SUBMISSION_ENABLED,
        "positions": [
            {
                "key": p.key,
                "title": p.title,
                "group": p.group,
                "input_kind": p.input_kind,
                "appendix": p.appendix,
                "required": p.required,
            }
            for p in POSITIONS
        ],
        "files": [
            {
                "slot": rule.slot,
                "position": rule.position,
                "formats": [
                    {
                        "extension": suffix,
                        "content_type": media_type,
                    }
                    for suffix, media_type in rule.formats
                ],
                "max_bytes": rule.max_bytes,
                "required": rule.required,
                "expert_visible": rule.expert_visible,
                "preview": rule.preview,
            }
            for rule in FILE_RULES
        ],
        "profile": {
            "sections": list(PROFILE_SECTIONS),
            "max_photos": PROFILE_MAX_PHOTOS,
            "min_photos": PROFILE_MIN_PHOTOS,
            "video_link_fields": list(
                PROFILE_PUBLICATION_LINK_FIELDS
            ),
        },
        "interactive_element": {
            "link_field": INTERACTIVE_LINK_FIELD,
            "instruction_slot": "interactive_instruction",
            "author_review_required": True,
        },
        "video": {
            "max_duration_seconds": VIDEO_MAX_DURATION_SECONDS,
            "min_width": VIDEO_MIN_WIDTH,
            "min_height": VIDEO_MIN_HEIGHT,
            "min_fps": VIDEO_MIN_FPS,
            "aspect_ratio": list(VIDEO_ASPECT_RATIO),
        },
        "presentation": {
            "max_pages": PRESENTATION_MAX_PAGES,
        },
        "signature_review_positions": [
            "application_form",
            "personal_data_consent",
            "nomination_protocol",
        ],
        "max_current_file_bytes": MAX_CURRENT_FILE_BYTES,
    }


def policy_sha256():
    serialized = json.dumps(
        policy_view(),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )

    return sha256(serialized.encode("utf-8")).hexdigest()
