"""Trusted internal promotion of verified job output.

No user authentication, database commit, or HTTP interface.
Receipts must originate from the trusted host queue.
Only a separate publication root is writable.
Unknown or incomplete outcomes are retained for reconciliation.
"""

from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import UUID, uuid5, NAMESPACE_URL

from app.services import competition_package_policy as policy
from app.services import competition_package_staging as staging
from app.services import competition_package_objects as objects

import preview_bundle as preview


PROMOTION_ENABLED = False
ORIGINAL_ONLY_SCHEMA = "contest-original-only-v1"


def original_only(bundle):
    return isinstance(bundle, dict) and bundle.get("schema") == ORIGINAL_ONLY_SCHEMA


def binding_for(scope, bundle):
    if original_only(bundle):
        return {"schema": ORIGINAL_ONLY_SCHEMA, **asdict(scope)}
    return {**asdict(scope), "manifest_sha256": bundle.manifest_sha256,
            "page_count": bundle.page_count, "total_bytes": bundle.total_bytes}



class PromotionError(ValueError):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def require(condition, code):
    if not condition:
        raise PromotionError(code)


def check_identity(job, plan, record):

    fields = (
        "competition_id",
        "application_id",
        "material_id",
        "version_id",
    )

    scope = preview.Scope(
        **record["scope"]
    )

    preview.check_scope(scope)

    for name in fields:

        require(
            getattr(scope, name)
            == job[name]
            == plan[name],
            "promotion.scope_mismatch",
        )

    operation = job["operation_id"]

    require(
        isinstance(operation, str)
        and str(UUID(operation)) == operation,
        "promotion.operation_invalid",
    )

    require(
        operation
        == plan["operation_id"]
        == record["operation_id"],
        "promotion.operation_mismatch",
    )

    version = str(uuid5(
        NAMESPACE_URL,
        policy.POLICY_ID + ":version:" + operation,
    ))

    require(
        version == scope.version_id,
        "promotion.version_mismatch",
    )

    require(
        scope.slot == job["slot"] == plan["slot"],
        "promotion.slot_mismatch",
    )

    require(
        record["filename"] == job["filename"],
        "promotion.filename_mismatch",
    )

    require(
        plan["policy_id"] == policy.POLICY_ID,
        "promotion.policy_mismatch",
    )

    expected_type = policy.expected_content_type(
        job["slot"], job["filename"]
    )

    policy.validate_upload_metadata(
        slot=job["slot"],
        filename=job["filename"],
        size_bytes=job["size_bytes"],
        declared_content_type=job["declared_content_type"],
    )

    policy.validate_detected_type(
        slot=job["slot"],
        filename=job["filename"],
        detected_content_type=record["detected_content_type"],
    )

    require(
        record["detected_content_type"] == expected_type,
        "promotion.content_type_mismatch",
    )

    require(
        isinstance(record["validator_id"], str)
        and bool(record["validator_id"])
        and len(record["validator_id"]) <= 128,
        "promotion.validator_identity_missing",
    )

    scan = record["scan"]
    original = record["published"]
    bundle = record["previews"]

    require(
        scan["scan_clean"] is True
        and scan["engine"] == "ClamAV",
        "promotion.scan_not_approved",
    )

    require(
        scope.source_sha256
        == job["sha256"]
        == scan["source_sha256"]
        == original["sha256"],
        "promotion.source_hash_mismatch",
    )

    require(
        type(job["size_bytes"]) is int
        and type(scan["source_size_bytes"]) is int
        and type(original["size_bytes"]) is int
        and job["size_bytes"]
        == scan["source_size_bytes"]
        == original["size_bytes"],
        "promotion.source_size_mismatch",
    )

    require(
        bundle["version_id"] == scope.version_id,
        "promotion.preview_version_mismatch",
    )

    if original_only(bundle):
        require(bundle == {"schema": ORIGINAL_ONLY_SCHEMA, "version_id": scope.version_id}
                and scope.slot != "video_profile", "promotion.original_only_invalid")
    else:
        require(
            preview.valid_hash(bundle["manifest_sha256"]),
            "promotion.manifest_hash_invalid",
        )

    require(
        original["storage_key"] == objects.storage_key(
            scope.competition_id,
            scope.application_id,
            operation,
        ),
        "promotion.storage_key_mismatch",
    )

    return scope


def check_storage_envelope(root):

    """Validate a dedicated trusted host mount.

    The mount envelope is not a private object directory.
    All actual storage roots below it remain subject to
    the existing strict private-directory validation.

    Host ACL qualification is required before activation.
    """

    require(
        isinstance(root, Path)
        and root.is_absolute()
        and root.is_dir()
        and not root.is_symlink()
        and root.resolve(strict=True) == root,
        "promotion.invalid_mount_envelope",
    )

    # Require an actual dedicated mount in the current
    # container namespace, not an arbitrary directory.

    mountpoints = {
        line.split()[4]
        for line in Path(
            "/proc/self/mountinfo"
        ).read_text(
            encoding="utf-8"
        ).splitlines()
        if len(line.split()) >= 6
    }

    require(
        str(root) in mountpoints,
        "promotion.dedicated_mount_required",
    )

    # Do not weaken existing private-directory checks.
    # Only the outer mount envelope has a separate role.

    for name in (
        "stage",
        "originals",
        "previews",
    ):

        child = root / name

        preview.private_directory(child)

        require(
            child.resolve(strict=True) == child
            and child.parent == root,
            "promotion.private_root_scope_invalid",
        )

    require(
        list((root / "stage").iterdir()) == [],
        "promotion.staging_not_empty",
    )


def checked_output(*, root, job, plan, record):

    scope = check_identity(job, plan, record)

    check_storage_envelope(root)

    original = record["published"]
    bundle = record["previews"]

    source = objects.resolve_verified_object(
        object_root=root / "originals",
        competition_id=scope.competition_id,
        application_id=scope.application_id,
        operation_id=job["operation_id"],
        key=original["storage_key"],
        size_bytes=original["size_bytes"],
        checksum=original["sha256"],
    )

    if original_only(bundle):
        require(not os.path.lexists(root / "previews" / scope.version_id),
                "promotion.unexpected_preview_directory")
        verified = bundle
    else:
        verified = preview.verify_bundle(
            root=root / "previews",
            scope=scope,
            expected_manifest_sha256=bundle["manifest_sha256"],
        )
        require(asdict(verified) == bundle, "promotion.preview_receipt_mismatch")

    return scope, source, verified


def verify_publication(*, root, job, plan, record):

    scope, source, bundle = checked_output(
        root=root,
        job=job,
        plan=plan,
        record=record,
    )

    require(
        list((root / "stage").iterdir()) == [],
        "promotion.staging_not_empty",
    )

    return {
        "source_sha256": scope.source_sha256,
        "detected_content_type": record["detected_content_type"],
        "published": record["published"],
        "preview": binding_for(scope, bundle),
    }


def promote(*, source_root, destination_root, job, plan, record):

    require(
        PROMOTION_ENABLED is True,
        "promotion.disabled",
    )

    check_storage_envelope(source_root)
    check_storage_envelope(destination_root)

    # The source job must be completely processed.
    # Its temporary working area must be private and empty.

    preview.private_directory(
        source_root / "work"
    )

    require(
        list((source_root / "work").iterdir()) == [],
        "promotion.source_work_not_empty",
    )

    require(
        not (
            os.statvfs(destination_root).f_flag
            & os.ST_RDONLY
        ),
        "promotion.destination_not_writable",
    )

    require(
        source_root != destination_root
        and source_root not in destination_root.parents
        and destination_root not in source_root.parents,
        "promotion.root_overlap",
    )

    require(
        os.statvfs(source_root).f_flag & os.ST_RDONLY,
        "promotion.source_not_read_only",
    )

    scope, original, bundle = checked_output(
        root=source_root,
        job=job,
        plan=plan,
        record=record,
    )

    for name in (
        "stage",
        "originals",
        "previews",
    ):
        staging.private_root(
            destination_root / name
        )

    require(
        list((destination_root / "stage").iterdir()) == [],
        "promotion.staging_not_empty",
    )

    if not original_only(bundle):
        version_directory = (
            source_root / "previews" / scope.version_id
        )

        # Re-read the canonical, already verified manifest.
        # Do not trust page metadata supplied independently.

        with preview.open_regular(
            version_directory / "manifest.json"
        ) as stream:

            raw = stream.read(
                preview.MAX_MANIFEST_BYTES + 1
            )

        require(
            0 < len(raw) <= preview.MAX_MANIFEST_BYTES,
            "promotion.manifest_size_invalid",
        )

        require(
            sha256(raw).hexdigest()
            == bundle.manifest_sha256,
            "promotion.manifest_hash_mismatch",
        )

        pages = tuple(
            preview.Page(**item)
            for item in json.loads(raw)["pages"]
        )

        require(
            preview.manifest_bytes(scope, pages) == raw,
            "promotion.manifest_not_canonical",
        )

        inputs = tuple(
            (
                version_directory / preview.page_name(page.number),
                page,
            )
            for page in pages
        )

    # Stream the original through the qualified staging
    # and immutable original storage components.

    with original.open("rb") as reader:

        with staging.stage_upload(
            root=destination_root / "stage",
            slot=job["slot"],
            filename=job["filename"],
            declared_size=job["size_bytes"],
            declared_content_type=job["declared_content_type"],
            expected_sha256=job["sha256"],
            chunks=iter(
                lambda: reader.read(65536),
                b"",
            ),
        ) as staged:

            published = objects.publish_object(
                staging_root=destination_root / "stage",
                object_root=destination_root / "originals",
                staged=staged,
                competition_id=scope.competition_id,
                application_id=scope.application_id,
                operation_id=job["operation_id"],
            )

    # Copy only the exact manifest-listed pages.

    if not original_only(bundle):
        stored = preview.publish_bundle(
            root=destination_root / "previews",
            job_root=source_root / "previews",
            scope=scope,
            inputs=inputs,
        )

        require(
            stored == bundle,
            "promotion.preview_changed",
        )

    promoted = {
        **record,
        "published": asdict(published),
    }

    evidence = verify_publication(
        root=destination_root,
        job=job,
        plan=plan,
        record=promoted,
    )

    # The source job remains intact.

    checked_output(
        root=source_root,
        job=job,
        plan=plan,
        record=record,
    )

    return {
        "record": promoted,
        "evidence": evidence,
    }
