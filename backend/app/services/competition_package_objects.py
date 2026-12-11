"""Private contest object storage candidate.

Internal primitives only. No HTTP routes or database writes.

The caller must enforce authorization, quotas, deadlines,
content validation and security scanning before publication.

A published object is not automatically an accepted material.
Only the database finalization layer may make it current.
"""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import os
import re
import stat
import tempfile
from uuid import UUID

from app.services.competition_package_policy import (
    validate_upload_metadata,
    get_file_rule,
)

from app.services.competition_package_staging import (
    StagedUpload,
    private_root,
    WRITE_BLOCK_BYTES,
)


OBJECT_NAMESPACE = "competition-package-v1"


class PackageObjectError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class PublishedObject:
    storage_key: str
    size_bytes: int
    sha256: str
    reused: bool


async def run_file_io(function, *args):
    """Wait for an active write before cancellation cleanup."""

    task = asyncio.create_task(
        asyncio.to_thread(function, *args)
    )

    try:
        return await asyncio.shield(task)

    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break

        if not task.cancelled():
            task.exception()

        raise


def write_chunk(stream, digest, chunk):
    view = memoryview(chunk)

    for offset in range(0, len(view), WRITE_BLOCK_BYTES):
        block = view[offset:offset + WRITE_BLOCK_BYTES]

        if stream.write(block) != len(block):
            raise PackageObjectError("objects.short_write")

        digest.update(block)


def flush_file(stream):
    stream.flush()
    os.fsync(stream.fileno())


def valid_hash(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[0-9a-f]{64}", value) is not None
    )


@asynccontextmanager
async def stage_async_upload(
    *,
    root,
    slot,
    filename,
    declared_size,
    declared_content_type,
    chunks,
    expected_sha256=None,
):
    rule = validate_upload_metadata(
        slot=slot,
        filename=filename,
        size_bytes=declared_size,
        declared_content_type=declared_content_type,
    )

    if (
        expected_sha256 is not None
        and not valid_hash(expected_sha256)
    ):
        raise PackageObjectError("objects.invalid_expected_hash")

    root = private_root(root)

    with tempfile.TemporaryDirectory(
        prefix="package-",
        dir=root,
    ) as directory:

        target = Path(directory) / "payload"

        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0)
        )

        fd = os.open(target, flags, 0o600)
        digest = sha256()
        received = 0

        with os.fdopen(fd, "wb") as stream:

            async for chunk in chunks:

                if not isinstance(chunk, bytes):
                    raise PackageObjectError("objects.invalid_chunk")

                if not chunk:
                    continue

                next_size = received + len(chunk)

                if next_size > rule.max_bytes:
                    raise PackageObjectError("objects.file_too_large")

                if next_size > declared_size:
                    raise PackageObjectError(
                        "objects.declared_size_exceeded"
                    )

                await run_file_io(
                    write_chunk, stream, digest, chunk
                )

                received = next_size

            if received != declared_size:
                raise PackageObjectError("objects.incomplete_upload")

            await run_file_io(flush_file, stream)

        checksum = digest.hexdigest()

        if (
            expected_sha256 is not None
            and expected_sha256 != checksum
        ):
            raise PackageObjectError("objects.hash_mismatch")

        await run_file_io(
            verify_file, target, received, checksum
        )

        yield StagedUpload(
            path=target,
            slot=slot,
            original_filename=filename,
            size_bytes=received,
            sha256=checksum,
        )


def canonical_uuid(value):
    if not isinstance(value, str):
        raise PackageObjectError("objects.invalid_identity")

    try:
        parsed = UUID(value)
    except ValueError:
        raise PackageObjectError(
            "objects.invalid_identity"
        ) from None

    if str(parsed) != value:
        raise PackageObjectError("objects.invalid_identity")

    return value


def storage_key(competition_id, application_id, operation_id):
    return "/".join((
        OBJECT_NAMESPACE,
        canonical_uuid(competition_id),
        canonical_uuid(application_id),
        canonical_uuid(operation_id) + ".bin",
    ))


def fsync_directory(path):
    flags = (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )

    fd = os.open(path, flags)

    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def object_parent(root, key, *, create):
    root = private_root(root)
    parts = key.split("/")

    if len(parts) != 4 or parts[0] != OBJECT_NAMESPACE:
        raise PackageObjectError("objects.invalid_storage_key")

    if not parts[3].endswith(".bin"):
        raise PackageObjectError("objects.invalid_storage_key")

    expected = storage_key(
        parts[1], parts[2], parts[3][:-4]
    )

    if expected != key:
        raise PackageObjectError("objects.invalid_storage_key")

    current = root

    for part in parts[:-1]:

        parent = current
        current = parent / part

        if create:
            try:
                current.mkdir(mode=0o700)
            except FileExistsError:
                pass

        private_root(current)

        if create:
            fsync_directory(parent)

    return current / parts[-1]


def verify_file(path, size, checksum):
    if type(size) is not int or size <= 0 or not valid_hash(checksum):
        raise PackageObjectError("objects.invalid_evidence")

    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )

    fd = os.open(path, flags)

    with os.fdopen(fd, "rb") as stream:

        info = os.fstat(stream.fileno())

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) & 0o077
            or info.st_size != size
        ):
            raise PackageObjectError("objects.file_identity_failed")

        digest = sha256()
        count = 0

        while True:
            block = stream.read(WRITE_BLOCK_BYTES)

            if not block:
                break

            count += len(block)

            if count > size:
                raise PackageObjectError("objects.size_changed")

            digest.update(block)

        after = os.fstat(stream.fileno())

        if (
            count != size
            or digest.hexdigest() != checksum
            or after.st_size != size
            or after.st_mtime_ns != info.st_mtime_ns
            or after.st_ino != info.st_ino
        ):
            raise PackageObjectError("objects.integrity_failed")

    return True


def publish_object(
    *,
    staging_root,
    object_root,
    staged,
    competition_id,
    application_id,
    operation_id,
):
    """Atomically link completed bytes without overwriting.

    Security and content approval must be enforced by caller.
    Use only an internally generated StagedUpload instance.

    If a post-link operation fails, do not delete the object:
    authoritative reconciliation must determine its outcome.
    """

    if not isinstance(staged, StagedUpload):
        raise PackageObjectError("objects.invalid_staged_upload")

    stage_root = private_root(staging_root)
    final_root = private_root(object_root)

    if (
        stage_root == final_root
        or stage_root in final_root.parents
        or final_root in stage_root.parents
    ):
        raise PackageObjectError("objects.roots_overlap")

    source = staged.path

    if (
        not isinstance(source, Path)
        or source.name != "payload"
        or source.parent.parent != stage_root
        or not source.parent.name.startswith("package-")
    ):
        raise PackageObjectError("objects.invalid_staged_path")

    private_root(source.parent)

    rule = get_file_rule(staged.slot)

    if staged.size_bytes > rule.max_bytes:
        raise PackageObjectError("objects.file_too_large")

    verify_file(
        source, staged.size_bytes, staged.sha256
    )

    key = storage_key(
        competition_id,
        application_id,
        operation_id,
    )

    target = object_parent(
        final_root, key, create=True
    )

    reused = False

    try:
        os.link(source, target, follow_symlinks=False)

    except FileExistsError:
        reused = True

    except OSError:
        raise PackageObjectError(
            "objects.atomic_link_unavailable"
        ) from None

    verify_file(
        target, staged.size_bytes, staged.sha256
    )

    fsync_directory(target.parent)

    return PublishedObject(
        storage_key=key,
        size_bytes=staged.size_bytes,
        sha256=staged.sha256,
        reused=reused,
    )


def resolve_verified_object(
    *,
    object_root,
    competition_id,
    application_id,
    operation_id,
    key,
    size_bytes,
    checksum,
):
    expected = storage_key(
        competition_id,
        application_id,
        operation_id,
    )

    if expected != key:
        raise PackageObjectError("objects.scope_mismatch")

    target = object_parent(
        object_root, key, create=False
    )

    verify_file(
        target, size_bytes, checksum
    )

    # Internal path only. Never return it to a browser.
    return target
