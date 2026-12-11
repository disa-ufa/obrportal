"""Bounded file staging for contest packages.

Internal source-only candidate. This module does not authorize
uploads, inspect document contents, publish files or modify
database records.

The caller supplies an approved private staging root and consumes
a completed staged file within the context manager.

HTTP integration, worker execution, request deadlines, quotas,
malware scanning and durable finalization are separate layers.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import os
import re
import stat
import tempfile

from app.services.competition_package_policy import (
    validate_upload_metadata,
)


WRITE_BLOCK_BYTES = 64 * 1024


class PackageStagingError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class StagedUpload:
    path: Path
    slot: str
    original_filename: str
    size_bytes: int
    sha256: str


def private_root(root):
    path = Path(root)

    if not path.is_absolute():
        raise PackageStagingError(
            "staging.root_not_absolute"
        )

    try:
        resolved = path.resolve(strict=True)
        info = path.stat()
    except OSError:
        raise PackageStagingError(
            "staging.root_unavailable"
        ) from None

    if path != resolved:
        raise PackageStagingError(
            "staging.root_not_canonical"
        )

    if not stat.S_ISDIR(info.st_mode):
        raise PackageStagingError(
            "staging.root_not_directory"
        )

    if info.st_uid != os.geteuid():
        raise PackageStagingError(
            "staging.root_owner_mismatch"
        )

    if stat.S_IMODE(info.st_mode) & 0o077:
        raise PackageStagingError(
            "staging.root_not_private"
        )

    return resolved


@contextmanager
def stage_upload(
    *,
    root,
    slot,
    filename,
    declared_size,
    declared_content_type,
    chunks,
    expected_sha256=None,
):
    """Write incoming bytes without accumulating a full file.

    This synchronous primitive is intended to run in a worker,
    not directly on the asynchronous HTTP event loop.

    The staged path is internal and valid only inside the
    context manager. It must not be exposed in API responses.
    """

    rule = validate_upload_metadata(
        slot=slot,
        filename=filename,
        size_bytes=declared_size,
        declared_content_type=declared_content_type,
    )

    if expected_sha256 is not None:

        if (
            not isinstance(expected_sha256, str)
            or re.fullmatch(
                r"[0-9a-f]{64}",
                expected_sha256
            ) is None
        ):
            raise PackageStagingError(
                "staging.invalid_expected_hash"
            )

    base = private_root(root)

    with tempfile.TemporaryDirectory(
        prefix="package-",
        dir=base,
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

            for chunk in chunks:

                if not isinstance(chunk, bytes):
                    raise PackageStagingError(
                        "staging.invalid_chunk"
                    )

                if not chunk:
                    continue

                next_size = received + len(chunk)

                if next_size > rule.max_bytes:
                    raise PackageStagingError(
                        "staging.file_too_large"
                    )

                if next_size > declared_size:
                    raise PackageStagingError(
                        "staging.declared_size_exceeded"
                    )

                view = memoryview(chunk)

                for offset in range(
                    0, len(view), WRITE_BLOCK_BYTES
                ):
                    block = view[
                        offset:offset + WRITE_BLOCK_BYTES
                    ]

                    written = stream.write(block)

                    if written != len(block):
                        raise PackageStagingError(
                            "staging.short_write"
                        )

                    digest.update(block)
                    received += written

            if received != declared_size:
                raise PackageStagingError(
                    "staging.incomplete_upload"
                )

            stream.flush()
            os.fsync(stream.fileno())

        actual_sha256 = digest.hexdigest()

        if (
            expected_sha256 is not None
            and actual_sha256 != expected_sha256
        ):
            raise PackageStagingError(
                "staging.hash_mismatch"
            )

        info = target.lstat()

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size != received
            or info.st_nlink != 1
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) & 0o077
        ):
            raise PackageStagingError(
                "staging.file_integrity_failed"
            )

        yield StagedUpload(
            path=target,
            slot=slot,
            original_filename=filename,
            size_bytes=received,
            sha256=actual_sha256,
        )

        # TemporaryDirectory removes the private staging
        # directory on success and on ordinary exceptions.
        # Abrupt process termination requires a separate
        # recovery/expiry mechanism.
