"""Unified contest-file processing candidate.

Trusted internal worker interface only.
Never deserialize scan approvals from an HTTP client.
Does not authorize users, commit database transactions,
launch scanners, or reconcile orphaned publications.
"""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import inspect
import os
from pathlib import Path
import re
import shutil
import tempfile
from uuid import UUID, uuid5, NAMESPACE_URL

from app.services import competition_package_policy as policy
from app.services import competition_package_staging as staging
from app.services import competition_package_objects as objects
from app.services import competition_package_image_validation as images

import pdf_validation as pdf
import word_validation as word
import video_validation as video
import preview_bundle as preview


PROCESSING_ENABLED = False

PDF_SLOTS = frozenset((
    "application_form",
    "personal_data_consent",
    "nomination_protocol",
    "presentation",
    "interactive_instruction",
))

IMAGE_SLOTS = frozenset((
    "poster",
    "profile_photo_1",
    "profile_photo_2",
    "profile_photo_3",
))

SUPPORTED_SLOTS = (
    PDF_SLOTS |
    IMAGE_SLOTS |
    {"lesson_plan", "video_profile"}
)


class ProcessingError(ValueError):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ScanEvidence:
    """Internal scan receipt, not an authentication token."""

    engine: str
    engine_version: str
    source_sha256: str
    source_size_bytes: int
    scan_clean: bool


ORIGINAL_ONLY_SCHEMA = "contest-original-only-v1"


@dataclass(frozen=True)
class OriginalOnly:
    schema: str
    version_id: str


@dataclass(frozen=True)
class ProcessingResult:
    scope: preview.Scope
    operation_id: str
    filename: str
    detected_content_type: str
    validator_id: str
    scan: ScanEvidence
    published: objects.PublishedObject
    previews: preview.StoredBundle | OriginalOnly

    def preview_binding(self):

        if isinstance(self.previews, OriginalOnly):
            return {"schema": ORIGINAL_ONLY_SCHEMA, **asdict(self.scope)}

        return {
            **asdict(self.scope),
            "manifest_sha256":
                self.previews.manifest_sha256,
            "page_count":
                self.previews.page_count,
            "total_bytes":
                self.previews.total_bytes,
        }


def require(condition, code):
    if not condition:
        raise ProcessingError(code)


def canonical_version_id(operation_id):

    try:

        valid = (
            isinstance(operation_id, str)
            and str(UUID(operation_id)) == operation_id
        )

    except (ValueError, TypeError, AttributeError):
        valid = False

    require(
        valid,
        "processing.invalid_operation_id",
    )

    return str(uuid5(
        NAMESPACE_URL,
        policy.POLICY_ID + ":version:" + operation_id,
    ))


def local_unscanned_allowed(application_id):
    # Identity syntax only. Authorization is enforced by the trusted host
    # preflight and the writer's locked Workspace transaction.
    if os.environ.get("ENVIRONMENT") != "local" or os.environ.get("OBR_LOCAL_UNSCANNED_TEST") != "1":
        return False
    try:
        return isinstance(application_id, str) and str(UUID(application_id)) == application_id
    except (ValueError, TypeError, AttributeError):
        return False


def verify_scan(staged, scan, *, application_id=None):

    require(
        type(scan) is ScanEvidence,
        "processing.scan_evidence_required",
    )

    require(
        (scan.scan_clean is True and scan.engine == "ClamAV")
        or (local_unscanned_allowed(application_id)
            and scan.scan_clean is False
            and scan.engine == "local-test-not-scanned"
            and scan.engine_version == "not-run"),
        "processing.scan_not_approved",
    )

    require(
        isinstance(scan.engine_version, str)
        and re.fullmatch(
            r"[0-9A-Za-z.+~-]{1,64}",
            scan.engine_version,
        ) is not None,
        "processing.scanner_version_invalid",
    )

    require(
        scan.source_sha256 == staged.sha256,
        "processing.scan_hash_mismatch",
    )

    require(
        type(scan.source_size_bytes) is int
        and scan.source_size_bytes == staged.size_bytes,
        "processing.scan_size_mismatch",
    )


def verify_staging(stage_root, staged):

    require(
        type(staged) is staging.StagedUpload,
        "processing.internal_staging_required",
    )

    path = staged.path

    require(
        isinstance(path, Path)
        and path.name == "payload"
        and path.parent.parent == stage_root
        and path.parent.name.startswith("package-")
        and path.resolve(strict=True) == path,
        "processing.staging_scope_invalid",
    )

    staging.private_root(path.parent)

    objects.verify_file(
        path, staged.size_bytes, staged.sha256
    )


def page_inputs(pages):

    return tuple(
        (
            page.path,
            preview.Page(
                number=page.number,
                width=page.width,
                height=page.height,
                size_bytes=page.size_bytes,
                sha256=page.sha256,
            ),
        )
        for page in pages
    )


def word_arguments(staged, source, work):

    signature = inspect.signature(
        word.validate_word
    )

    require(
        tuple(signature.parameters) == (
            "slot",
            "source",
            "extension",
            "work_root",
            "expected_sha256",
            "render_previews",
        ),
        "processing.word_contract_mismatch",
    )

    require(
        all(
            parameter.kind ==
                inspect.Parameter.KEYWORD_ONLY
            for parameter in signature.parameters.values()
        ),
        "processing.word_contract_mismatch",
    )

    extensions = {
        ".doc": ".doc",
        ".docx": ".docx",
    }

    suffix = Path(
        staged.original_filename
    ).suffix.lower()

    require(
        suffix in extensions
        and source.suffix.lower() == suffix,
        "processing.word_extension_invalid",
    )

    return {
        "slot": staged.slot,
        "source": source,
        "extension": extensions[suffix],
        "work_root": work,
        "expected_sha256": staged.sha256,
    }


@contextmanager
def validated_inputs(
    *,
    staged,
    stage_root,
    work,
    render_previews=True,
):

    slot = staged.slot

    expected = policy.expected_content_type(
        slot,
        staged.original_filename,
    )

    if slot in PDF_SLOTS:

        with pdf.validate_pdf(
            slot=slot,
            source=staged.path,
            work_root=work,
            expected_sha256=staged.sha256,
            render_previews=render_previews,
        ) as result:

            yield (
                expected,
                result.validator_id,
                page_inputs(result.pages),
            )

    elif slot == "lesson_plan":

        # The staging filename is deliberately "payload".
        # Word receives a private copy with a safe extension.
        suffix = Path(
            staged.original_filename
        ).suffix.lower()

        require(
            suffix in (".doc", ".docx"),
            "processing.word_extension_invalid",
        )

        source = work / ("source" + suffix)

        with staged.path.open("rb") as original:

            with preview.create_private(source) as target:

                shutil.copyfileobj(
                    original, target, 65536
                )

                target.flush()
                os.fsync(target.fileno())

        require(
            source.stat().st_size == staged.size_bytes
            and pdf.digest(source) == staged.sha256,
            "processing.word_copy_mismatch",
        )

        arguments = word_arguments(
            staged, source, work
        )

        with word.validate_word(
            **arguments, render_previews=render_previews
        ) as result:

            require(
                result.source_sha256 == staged.sha256,
                "processing.word_result_hash_mismatch",
            )

            require(
                hasattr(result, "pages"),
                "processing.word_result_contract_mismatch",
            )

            require(
                getattr(
                    result,
                    "detected_content_type",
                    expected,
                ) == expected,
                "processing.detected_type_mismatch",
            )

            require(
                pdf.digest(source) == staged.sha256,
                "processing.word_copy_changed",
            )

            yield (
                expected,
                result.validator_id,
                page_inputs(result.pages),
            )

        require(
            pdf.digest(source) == staged.sha256,
            "processing.word_copy_changed",
        )

    elif slot in IMAGE_SLOTS:

        result = images.validate_image(
            staging_root=stage_root,
            staged=staged,
            render_previews=render_previews,
        )

        require(
            result.source_sha256 == staged.sha256,
            "processing.image_hash_mismatch",
        )

        if not render_previews:
            yield (result.detected_content_type, result.validator_id, ())
            return

        require(
            result.preview_content_type == "image/png",
            "processing.image_preview_type_invalid",
        )

        target = work / "image-preview.png"

        with preview.create_private(target) as output:

            output.write(result.preview_bytes)
            output.flush()
            os.fsync(output.fileno())

        yield (
            result.detected_content_type,
            result.validator_id,
            (
                (
                    target,
                    preview.Page(
                        number=1,
                        width=result.preview_width,
                        height=result.preview_height,
                        size_bytes=len(result.preview_bytes),
                        sha256=result.preview_sha256,
                    ),
                ),
            ),
        )

    elif slot == "video_profile":

        with video.validate_video(
            slot=slot,
            source=staged.path,
            work_root=work,
            expected_sha256=staged.sha256,
        ) as result:

            require(
                result.source_sha256 == staged.sha256,
                "processing.video_hash_mismatch",
            )

            yield (
                result.detected_content_type,
                result.validator_id,
                (
                    (
                        result.preview_path,
                        preview.Page(
                            number=1,
                            width=result.preview_width,
                            height=result.preview_height,
                            size_bytes=result.preview_size_bytes,
                            sha256=result.preview_sha256,
                        ),
                    ),
                ),
            )

    else:

        raise ProcessingError(
            "processing.unsupported_slot"
        )


def process_staged(
    *,
    staged,
    scan,
    scope,
    operation_id,
    stage_root,
    object_root,
    preview_root,
    work_root,
    render_previews=True,
):

    require(type(render_previews) is bool, "processing.invalid_render_mode")
    require(render_previews or staged.slot != "video_profile", "processing.video_requires_legacy_mode")

    require(
        PROCESSING_ENABLED is True,
        "processing.disabled",
    )

    roots = (
        stage_root,
        object_root,
        preview_root,
        work_root,
    )

    for root in roots:
        staging.private_root(root)

    for index, first in enumerate(roots):

        for second in roots[index + 1:]:

            require(
                first != second
                and first not in second.parents
                and second not in first.parents,
                "processing.storage_roots_overlap",
            )

    verify_staging(stage_root, staged)

    preview.check_scope(scope)

    require(
        staged.slot in SUPPORTED_SLOTS,
        "processing.unsupported_slot",
    )

    require(
        scope.slot == staged.slot
        and scope.source_sha256 == staged.sha256,
        "processing.scope_mismatch",
    )

    require(
        scope.version_id ==
        canonical_version_id(operation_id),
        "processing.version_identity_mismatch",
    )

    objects.storage_key(
        scope.competition_id,
        scope.application_id,
        operation_id,
    )

    verify_scan(staged, scan, application_id=scope.application_id)

    expected = policy.expected_content_type(
        staged.slot,
        staged.original_filename,
    )

    policy.validate_upload_metadata(
        slot=staged.slot,
        filename=staged.original_filename,
        size_bytes=staged.size_bytes,
        declared_content_type=expected,
    )

    with tempfile.TemporaryDirectory(
        prefix="process-job-",
        dir=work_root,
    ) as temporary:

        work = Path(temporary).resolve()

        with validated_inputs(
            staged=staged,
            stage_root=stage_root,
            work=work,
            render_previews=render_previews,
        ) as result:

            detected, validator_id, inputs = result

            policy.validate_detected_type(
                slot=staged.slot,
                filename=staged.original_filename,
                detected_content_type=detected,
            )

            require(
                detected == expected,
                "processing.detected_type_mismatch",
            )

            verify_staging(
                stage_root, staged
            )

            verify_scan(
                staged, scan, application_id=scope.application_id
            )

            if render_previews:
                stored = preview.publish_bundle(
                    root=preview_root,
                    job_root=work,
                    scope=scope,
                    inputs=inputs,
                )
            else:
                require(not inputs, "processing.unexpected_preview_inputs")
                require(not list(preview_root.iterdir()), "processing.unexpected_preview_files")
                stored = OriginalOnly(ORIGINAL_ONLY_SCHEMA, scope.version_id)

        # A partial publication must never create
        # a successful receipt. Published objects are
        # not removed automatically on uncertain outcomes.

        verify_staging(
            stage_root, staged
        )

        published = objects.publish_object(
            staging_root=stage_root,
            object_root=object_root,
            staged=staged,
            competition_id=scope.competition_id,
            application_id=scope.application_id,
            operation_id=operation_id,
        )

        require(
            published.sha256 == scope.source_sha256
            and published.size_bytes == staged.size_bytes,
            "processing.publication_identity_mismatch",
        )

        if render_previews:
            verified = preview.verify_bundle(
                root=preview_root,
                scope=scope,
                expected_manifest_sha256=(
                    stored.manifest_sha256
                ),
            )

            require(
                verified == stored,
                "processing.preview_reverification_failed",
            )

    return ProcessingResult(
        scope=scope,
        operation_id=operation_id,
        filename=staged.original_filename,
        detected_content_type=detected,
        validator_id=validator_id,
        scan=scan,
        published=published,
        previews=stored,
    )
