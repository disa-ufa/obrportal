"""Version-scoped preview storage candidate.

Only trusted internal job orchestration may publish.
No HTTP authorization or malware verdict is provided here.
A trusted database must retain the returned manifest hash.
The storage root must be private and controlled by one service.
"""

from contextlib import ExitStack
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
from uuid import UUID


MIB = 1024 * 1024
MAX_BUNDLE_BYTES = 64 * MIB
MAX_MANIFEST_BYTES = 65536
SCHEMA = "contest-preview-bundle-v1"

SLOTS = {
    "application_form": (50, 8 * MIB),
    "personal_data_consent": (50, 8 * MIB),
    "nomination_protocol": (50, 8 * MIB),
    "presentation": (7, 8 * MIB),
    "interactive_instruction": (50, 8 * MIB),
    "lesson_plan": (50, 8 * MIB),
    "poster": (1, 12 * MIB),
    "profile_photo_1": (1, 12 * MIB),
    "profile_photo_2": (1, 12 * MIB),
    "profile_photo_3": (1, 12 * MIB),
    "video_profile": (1, 4 * MIB),
}


class PreviewError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Scope:
    competition_id: str
    application_id: str
    material_id: str
    version_id: str
    slot: str
    source_sha256: str


@dataclass(frozen=True)
class Page:
    number: int
    width: int
    height: int
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class StoredBundle:
    version_id: str
    manifest_sha256: str
    page_count: int
    total_bytes: int


def require(condition, code):
    if not condition:
        raise PreviewError(code)


def valid_hash(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[a-f0-9]{64}", value)
        is not None
    )


def valid_uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def check_scope(scope):
    require(type(scope) is Scope, "preview.invalid_scope")

    for value in (
        scope.competition_id,
        scope.application_id,
        scope.material_id,
        scope.version_id,
    ):
        require(valid_uuid(value), "preview.invalid_scope")

    require(scope.slot in SLOTS, "preview.invalid_slot")
    require(valid_hash(scope.source_sha256), "preview.invalid_source_hash")


def private_directory(path):
    require(
        isinstance(path, Path)
        and path.is_absolute()
        and path.resolve(strict=True) == path,
        "preview.invalid_directory",
    )

    info = path.lstat()

    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and not stat.S_IMODE(info.st_mode) & 0o077,
        "preview.directory_not_private",
    )

    return path


def page_name(number):
    return "page-%03d.png" % number


def manifest_bytes(scope, pages):
    check_scope(scope)

    maximum, max_page_bytes = SLOTS[scope.slot]

    require(
        1 <= len(pages) <= maximum,
        "preview.page_count_invalid",
    )

    if maximum == 1:
        require(len(pages) == 1, "preview.page_count_invalid")

    total = 0

    for number, page in enumerate(pages, 1):
        require(type(page) is Page, "preview.invalid_page")

        require(
            type(page.number) is int and page.number == number,
            "preview.page_sequence_invalid",
        )

        require(
            type(page.width) is int
            and type(page.height) is int
            and 1 <= page.width <= 1600
            and 1 <= page.height <= 1600,
            "preview.dimensions_invalid",
        )

        if scope.slot == "video_profile":
            require(
                (page.width, page.height) == (960, 540),
                "preview.dimensions_invalid",
            )

        require(
            type(page.size_bytes) is int
            and 0 < page.size_bytes <= max_page_bytes,
            "preview.page_size_invalid",
        )

        require(valid_hash(page.sha256), "preview.page_hash_invalid")

        total += page.size_bytes

    require(total <= MAX_BUNDLE_BYTES, "preview.bundle_size_exceeded")

    data = {
        "schema": SCHEMA,
        "scope": asdict(scope),
        "pages": [asdict(page) for page in pages],
    }

    encoded = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")

    require(
        len(encoded) <= MAX_MANIFEST_BYTES,
        "preview.manifest_size_exceeded",
    )

    return encoded


def open_regular(path):
    fd = os.open(
        path,
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
    )

    try:
        info = os.fstat(fd)

        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1,
            "preview.invalid_file",
        )

        return os.fdopen(fd, "rb")

    except BaseException:
        os.close(fd)
        raise


def create_private(path):
    fd = os.open(
        path,
        os.O_WRONLY | os.O_CREAT |
        os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )

    return os.fdopen(fd, "wb")


def sync_directory(path):
    fd = os.open(
        path,
        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
    )

    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def verify_page(path, page, destination=None):
    """Bounded byte copy and integrity check.

    Full content decoding belongs to the isolated validator.
    This checks identity, size and PNG header dimensions.
    """

    checksum = sha256()
    received = 0
    header = bytearray()

    with ExitStack() as stack:

        source = stack.enter_context(open_regular(path))

        require(
            os.fstat(source.fileno()).st_size == page.size_bytes,
            "preview.page_size_mismatch",
        )

        target = None

        if destination is not None:
            target = stack.enter_context(
                create_private(destination)
            )

        while True:
            block = source.read(65536)

            if not block:
                break

            received += len(block)

            require(
                received <= page.size_bytes,
                "preview.page_size_mismatch",
            )

            checksum.update(block)

            if len(header) < 24:
                header.extend(block[:24 - len(header)])

            if target is not None:
                target.write(block)

        require(
            received == page.size_bytes,
            "preview.page_size_mismatch",
        )

        require(
            checksum.hexdigest() == page.sha256,
            "preview.page_hash_mismatch",
        )

        require(
            len(header) == 24
            and header[:8] == b"\x89PNG\r\n\x1a\n"
            and header[8:12] == b"\x00\x00\x00\x0d"
            and header[12:16] == b"IHDR",
            "preview.png_header_invalid",
        )

        width, height = struct.unpack(
            ">II", header[16:24]
        )

        require(
            (width, height) == (page.width, page.height),
            "preview.png_dimensions_mismatch",
        )

        if target is not None:
            target.flush()
            os.fsync(target.fileno())


def verify_bundle(*, root, scope, expected_manifest_sha256):
    check_scope(scope)

    require(
        valid_hash(expected_manifest_sha256),
        "preview.invalid_manifest_hash",
    )

    root = private_directory(root)

    directory = root / scope.version_id

    require(
        os.path.lexists(directory),
        "preview.bundle_missing",
    )

    private_directory(directory)

    manifest = directory / "manifest.json"

    require(
        manifest.is_file() and not manifest.is_symlink(),
        "preview.bundle_incomplete",
    )

    with open_regular(manifest) as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)

    require(
        0 < len(raw) <= MAX_MANIFEST_BYTES,
        "preview.manifest_size_exceeded",
    )

    require(
        sha256(raw).hexdigest() == expected_manifest_sha256,
        "preview.manifest_hash_mismatch",
    )

    try:
        data = json.loads(raw)

        require(
            data["scope"] == asdict(scope),
            "preview.scope_mismatch",
        )

        pages = tuple(
            Page(**item) for item in data["pages"]
        )

        require(
            manifest_bytes(scope, pages) == raw,
            "preview.manifest_not_canonical",
        )

    except PreviewError:
        raise

    except (ValueError, TypeError, KeyError, RecursionError):
        raise PreviewError(
            "preview.manifest_invalid"
        ) from None

    expected_files = {"manifest.json"} | {
        page_name(page.number)
        for page in pages
    }

    require(
        {entry.name for entry in directory.iterdir()}
        == expected_files,
        "preview.bundle_inventory_mismatch",
    )

    for page in pages:
        verify_page(
            directory / page_name(page.number),
            page,
        )

    return StoredBundle(
        version_id=scope.version_id,
        manifest_sha256=expected_manifest_sha256,
        page_count=len(pages),
        total_bytes=sum(page.size_bytes for page in pages),
    )


def publish_bundle(*, root, job_root, scope, inputs):
    """Publish once. Never replace an existing version.

    inputs: bounded tuple of (trusted preview path, Page).
    The manifest is committed last.
    Incomplete crash remnants require later reconciliation.
    """

    check_scope(scope)

    root = private_directory(root)
    job_root = private_directory(job_root)

    require(
        root != job_root
        and root not in job_root.parents
        and job_root not in root.parents,
        "preview.root_scope_overlap",
    )

    require(
        isinstance(inputs, tuple)
        and 1 <= len(inputs) <= SLOTS[scope.slot][0],
        "preview.page_count_invalid",
    )

    pages = tuple(page for _, page in inputs)
    raw = manifest_bytes(scope, pages)
    manifest_hash = sha256(raw).hexdigest()

    for path, page in inputs:
        require(
            isinstance(path, Path)
            and path.is_absolute()
            and job_root in path.parents
            and path.resolve(strict=True) == path,
            "preview.invalid_job_path",
        )

    directory = root / scope.version_id

    try:
        directory.mkdir(mode=0o700)

    except FileExistsError:

        # Existing complete and identical version:
        # idempotent replay. Never overwrite.
        return verify_bundle(
            root=root,
            scope=scope,
            expected_manifest_sha256=manifest_hash,
        )

    committed = False

    try:
        private_directory(directory)

        for path, page in inputs:

            destination = directory / page_name(
                page.number
            )

            verify_page(path, page, destination)

        pending = directory / ".manifest.pending"

        with create_private(pending) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())

        # All files are present before the commit marker.
        os.rename(
            pending,
            directory / "manifest.json",
        )

        committed = True

        sync_directory(directory)
        sync_directory(root)

        return verify_bundle(
            root=root,
            scope=scope,
            expected_manifest_sha256=manifest_hash,
        )

    finally:
        if not committed:
            shutil.rmtree(directory)
            sync_directory(root)
