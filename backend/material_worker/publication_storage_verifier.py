"""Independent, read-only contest publication storage verifier.

Internal Linux worker interface only.
The publication root is trusted process configuration, never request input.
No database access, promotion, deletion, repair or automatic retry.

A successful result describes verified evidence at the time of inspection.
Host ACLs and exclusive publication orchestration remain mandatory.
"""

from contextlib import ExitStack
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import struct
import sys
from uuid import uuid5, NAMESPACE_URL

from app.services import competition_package_policy as policy
from app.services import competition_package_objects as objects

import preview_bundle as preview


BLOCK_BYTES = 64 * 1024
INTENT_SCHEMA = "obrportal-publication-intent-v1"


class StorageVerificationError(ValueError):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def require(condition, code):
    if not condition:
        raise StorageVerificationError(code)


def require_platform():
    require(
        sys.platform == "linux",
        "storage.linux_required",
    )

    require(
        os.geteuid() != 0,
        "storage.privileged_user_denied",
    )

    require(
        all(
            hasattr(os, name)
            for name in (
                "O_PATH",
                "O_NOFOLLOW",
                "O_DIRECTORY",
                "O_NONBLOCK",
                "O_CLOEXEC",
                "ST_RDONLY",
            )
        )
        and os.open in os.supports_dir_fd
        and os.scandir in os.supports_fd,
        "storage.secure_open_unavailable",
    )


def mount_id(fd):
    with open(
        "/proc/self/fdinfo/" + str(fd),
        "r",
        encoding="ascii",
    ) as stream:

        matches = [
            line.split(":", 1)[1].strip()
            for line in stream
            if line.startswith("mnt_id:")
        ]

    require(
        len(matches) == 1
        and matches[0].isdigit(),
        "storage.mount_identity_unavailable",
    )

    return int(matches[0])


def require_read_only(fd):
    require(
        bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY),
        "storage.read_only_mount_required",
    )


def identity(info):
    return (
        info.st_dev,
        info.st_ino,
        stat.S_IFMT(info.st_mode),
    )


def fingerprint(info):
    # Access time is deliberately excluded.
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_uid,
        info.st_gid,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def valid_component(name):
    return (
        isinstance(name, str)
        and bool(name)
        and name not in (".", "..")
        and "/" not in name
        and "\\" not in name
        and "\x00" not in name
    )


def require_private_directory(info):
    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and not stat.S_IMODE(info.st_mode) & 0o077,
        "storage.directory_not_private",
    )


def require_private_file(info):
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.geteuid()
        and not stat.S_IMODE(info.st_mode) & 0o077
        and info.st_nlink == 1,
        "storage.file_identity_invalid",
    )


class ReadTree:
    """Hold directory and file descriptors until final verification."""

    def __init__(self, stack, root):

        self.stack = stack
        self.entries = []
        self.root_mount = None

        require(
            isinstance(root, Path)
            and root.is_absolute()
            and root.anchor == "/"
            and len(root.parts) >= 2
            and all(
                valid_component(part)
                for part in root.parts[1:]
            ),
            "storage.invalid_root",
        )

        flags = (
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW
            | os.O_CLOEXEC
        )

        parent = self.keep(os.open("/", flags))

        for component in root.parts[1:]:

            child = self.keep(
                os.open(
                    component,
                    flags,
                    dir_fd=parent,
                )
            )

            info = os.fstat(child)

            self.remember(
                parent,
                component,
                child,
                info,
                stable=False,
            )

            previous = parent
            parent = child

        self.root = parent
        self.root_mount = mount_id(self.root)

        require(
            self.root_mount != mount_id(previous),
            "storage.dedicated_mount_required",
        )

        require_read_only(self.root)

    def keep(self, fd):
        self.stack.callback(os.close, fd)
        return fd

    def remember(
        self,
        parent,
        name,
        fd,
        info,
        *,
        stable,
    ):
        self.entries.append((
            parent,
            name,
            fd,
            fingerprint(info) if stable else identity(info),
            mount_id(fd),
            stable,
        ))

    def check_mount(self, fd):
        require(
            mount_id(fd) == self.root_mount,
            "storage.nested_mount_denied",
        )

        require_read_only(fd)

    def directory(self, parent, name):

        require(
            valid_component(name),
            "storage.invalid_path_component",
        )

        fd = self.keep(
            os.open(
                name,
                os.O_RDONLY
                | os.O_DIRECTORY
                | os.O_NOFOLLOW
                | os.O_CLOEXEC,
                dir_fd=parent,
            )
        )

        info = os.fstat(fd)

        require_private_directory(info)
        self.check_mount(fd)

        self.remember(
            parent,
            name,
            fd,
            info,
            stable=True,
        )

        return fd

    def regular(self, parent, name):

        require(
            valid_component(name),
            "storage.invalid_path_component",
        )

        # O_PATH inspects the actual directory entry without
        # opening a FIFO, socket or device for data access.
        pinned = self.keep(
            os.open(
                name,
                os.O_PATH
                | os.O_NOFOLLOW
                | os.O_CLOEXEC,
                dir_fd=parent,
            )
        )

        info = os.fstat(pinned)

        require_private_file(info)

        require(
            mount_id(pinned) == self.root_mount,
            "storage.nested_mount_denied",
        )

        # Reopen the already pinned regular inode, not the
        # original pathname. This proc path is internal.
        fd = self.keep(
            os.open(
                "/proc/self/fd/" + str(pinned),
                os.O_RDONLY
                | os.O_NONBLOCK
                | os.O_CLOEXEC,
            )
        )

        require(
            fingerprint(os.fstat(fd)) == fingerprint(info),
            "storage.file_changed_during_open",
        )

        self.check_mount(fd)

        self.remember(
            parent,
            name,
            fd,
            info,
            stable=True,
        )

        return fd, info

    def inventory(self, directory, expected):

        remaining = set(expected)

        # A fresh directory description avoids dependence
        # on the scan position of earlier inspections.
        fd = os.open(
            ".",
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW
            | os.O_CLOEXEC,
            dir_fd=directory,
        )

        try:

            with os.scandir(fd) as entries:

                for entry in entries:

                    require(
                        entry.name in remaining,
                        "storage.inventory_mismatch",
                    )

                    remaining.remove(entry.name)

        finally:
            os.close(fd)

        require(
            not remaining,
            "storage.inventory_mismatch",
        )

    def recheck(self):

        require_read_only(self.root)

        for (
            parent,
            name,
            fd,
            expected,
            expected_mount,
            stable,
        ) in self.entries:

            project = fingerprint if stable else identity

            require(
                project(os.fstat(fd)) == expected,
                "storage.open_entry_changed",
            )

            require(
                mount_id(fd) == expected_mount,
                "storage.mount_changed",
            )

            # Confirm that the name still refers to the same
            # object, not just that the old descriptor is valid.
            reopened = os.open(
                name,
                os.O_PATH
                | os.O_NOFOLLOW
                | os.O_CLOEXEC,
                dir_fd=parent,
            )

            try:

                require(
                    project(os.fstat(reopened)) == expected,
                    "storage.path_identity_changed",
                )

                require(
                    mount_id(reopened) == expected_mount,
                    "storage.path_mount_changed",
                )

            finally:
                os.close(reopened)


def read_checked(
    tree,
    directory,
    name,
    expected_hash,
    *,
    expected_size=None,
    maximum,
    capture=False,
):

    require(
        objects.valid_hash(expected_hash),
        "storage.invalid_expected_hash",
    )

    require(
        type(maximum) is int and maximum > 0,
        "storage.invalid_size_limit",
    )

    fd, before = tree.regular(directory, name)

    size = before.st_size

    require(
        0 < size <= maximum,
        "storage.file_size_invalid",
    )

    if expected_size is not None:

        require(
            type(expected_size) is int
            and size == expected_size,
            "storage.file_size_mismatch",
        )

    digest = sha256()
    count = 0

    header = bytearray()

    captured = bytearray() if capture else None

    while True:

        block = os.read(
            fd,
            min(BLOCK_BYTES, size - count + 1),
        )

        if not block:
            break

        count += len(block)

        require(
            count <= size,
            "storage.file_size_changed",
        )

        digest.update(block)

        if len(header) < 24:
            header.extend(block[:24 - len(header)])

        if captured is not None:
            captured.extend(block)

    require(
        count == size,
        "storage.file_size_changed",
    )

    require(
        digest.hexdigest() == expected_hash,
        "storage.file_hash_mismatch",
    )

    require(
        fingerprint(os.fstat(fd)) == fingerprint(before),
        "storage.file_changed_during_read",
    )

    return (
        count,
        bytes(header),
        bytes(captured) if capture else None,
    )


def checked_intent(intent):

    require(
        type(intent) is dict
        and intent["schema"] == INTENT_SCHEMA,
        "storage.intent_schema_invalid",
    )

    for field in (
        "competition_id",
        "application_id",
        "material_id",
        "version_id",
        "actor_id",
        "operation_id",
    ):
        objects.canonical_uuid(intent[field])

    slot = intent["slot"]

    rule = policy.validate_upload_metadata(
        slot=slot,
        filename=intent["filename"],
        size_bytes=intent["size_bytes"],
        declared_content_type=intent["declared_content_type"],
    )

    policy.validate_detected_type(
        slot=slot,
        filename=intent["filename"],
        detected_content_type=intent["detected_content_type"],
    )

    require(
        intent["slot_key"] == "package_v1_" + slot
        and intent["material_type"] == policy.MATERIAL_TYPE,
        "storage.intent_material_mismatch",
    )

    require(
        objects.valid_hash(intent["sha256"]),
        "storage.intent_hash_invalid",
    )

    expected_version = str(uuid5(
        NAMESPACE_URL,
        policy.POLICY_ID + ":version:" + intent["operation_id"],
    ))

    require(
        intent["version_id"] == expected_version,
        "storage.version_identity_mismatch",
    )

    key = objects.storage_key(
        intent["competition_id"],
        intent["application_id"],
        intent["operation_id"],
    )

    require(
        intent["storage_key"] == key,
        "storage.original_key_mismatch",
    )

    scope = preview.Scope(
        competition_id=intent["competition_id"],
        application_id=intent["application_id"],
        material_id=intent["material_id"],
        version_id=intent["version_id"],
        slot=slot,
        source_sha256=intent["sha256"],
    )

    preview.check_scope(scope)

    validation = intent["validation_result"]

    require(
        type(validation) is dict
        and validation["decision"] == "passed",
        "storage.validation_evidence_invalid",
    )

    binding = validation["preview"]

    if type(binding) is dict and binding.get("schema") == "contest-original-only-v1":
        require(slot != "video_profile" and binding == {
            "schema": "contest-original-only-v1", **asdict(scope)
        }, "storage.original_only_binding_invalid")
        return rule, key, scope, binding

    require(
        type(binding) is dict
        and set(binding) == (
            set(asdict(scope))
            | {
                "schema",
                "manifest_sha256",
                "page_count",
                "total_bytes",
            }
        ),
        "storage.preview_binding_invalid",
    )

    require(
        binding["schema"] == preview.SCHEMA,
        "storage.preview_schema_invalid",
    )

    for name, value in asdict(scope).items():

        require(
            type(binding[name]) is str
            and binding[name] == value,
            "storage.preview_scope_mismatch",
        )

    require(
        preview.valid_hash(binding["manifest_sha256"]),
        "storage.manifest_hash_invalid",
    )

    maximum_pages, per_page = preview.SLOTS[slot]

    require(
        type(binding["page_count"]) is int
        and 1 <= binding["page_count"] <= maximum_pages,
        "storage.preview_page_count_invalid",
    )

    require(
        type(binding["total_bytes"]) is int
        and binding["page_count"] <= binding["total_bytes"]
        <= min(
            preview.MAX_BUNDLE_BYTES,
            binding["page_count"] * per_page,
        ),
        "storage.preview_total_bytes_invalid",
    )

    return rule, key, scope, binding


def verify_original(tree, originals, intent, key, rule):

    parts = key.split("/")

    require(
        len(parts) == 4,
        "storage.original_key_invalid",
    )

    parent = originals

    for component in parts[:-1]:
        parent = tree.directory(parent, component)

    actual_size, _, _ = read_checked(
        tree,
        parent,
        parts[-1],
        intent["sha256"],
        expected_size=intent["size_bytes"],
        maximum=rule.max_bytes,
    )

    # The historical 'reused' flag is not an observable
    # filesystem property and must not be fabricated.
    return {
        "storage_key": key,
        "size_bytes": actual_size,
        "sha256": intent["sha256"],
    }


def verify_previews(tree, previews, scope, binding):

    directory = tree.directory(
        previews,
        scope.version_id,
    )

    _, _, raw = read_checked(
        tree,
        directory,
        "manifest.json",
        binding["manifest_sha256"],
        maximum=preview.MAX_MANIFEST_BYTES,
        capture=True,
    )

    data = json.loads(raw)

    require(
        type(data) is dict
        and set(data) == {"schema", "scope", "pages"}
        and data["schema"] == preview.SCHEMA
        and data["scope"] == asdict(scope)
        and type(data["pages"]) is list,
        "storage.manifest_scope_mismatch",
    )

    require(
        len(data["pages"]) == binding["page_count"],
        "storage.manifest_page_count_mismatch",
    )

    pages = tuple(
        preview.Page(**item)
        for item in data["pages"]
    )

    # Reuse the qualified canonical manifest serializer.
    # This also rejects duplicate keys, noncanonical JSON,
    # invalid page sequence and slot-specific limit violations.
    require(
        preview.manifest_bytes(scope, pages) == raw,
        "storage.manifest_not_canonical",
    )

    expected_files = {"manifest.json"} | {
        preview.page_name(page.number)
        for page in pages
    }

    tree.inventory(directory, expected_files)

    total = 0

    for page in pages:

        size, header, _ = read_checked(
            tree,
            directory,
            preview.page_name(page.number),
            page.sha256,
            expected_size=page.size_bytes,
            maximum=preview.SLOTS[scope.slot][1],
        )

        require(
            len(header) == 24
            and header[:8] == b"\x89PNG\r\n\x1a\n"
            and header[8:12] == b"\x00\x00\x00\x0d"
            and header[12:16] == b"IHDR",
            "storage.png_header_invalid",
        )

        require(
            struct.unpack(">II", header[16:24])
            == (page.width, page.height),
            "storage.png_dimensions_mismatch",
        )

        total += size

        require(
            total <= preview.MAX_BUNDLE_BYTES,
            "storage.preview_total_limit_exceeded",
        )

    require(
        total == binding["total_bytes"],
        "storage.preview_total_bytes_mismatch",
    )

    tree.inventory(directory, expected_files)

    return {
        **asdict(scope),
        "manifest_sha256": sha256(raw).hexdigest(),
        "page_count": len(pages),
        "total_bytes": total,
    }


def verify_storage(*, root, intent):
    """Return fresh evidence, or fail without a successful result.

    Only the trusted host adapter may supply root.
    Do not use a root from HTTP, intent or database fields.
    """

    try:

        require_platform()

        try:

            rule, key, scope, binding = checked_intent(intent)

        except StorageVerificationError:
            raise

        except Exception:
            raise StorageVerificationError(
                "storage.intent_invalid"
            ) from None

        with ExitStack() as stack:

            tree = ReadTree(stack, root)

            stage = tree.directory(tree.root, "stage")
            originals = tree.directory(tree.root, "originals")
            previews = tree.directory(tree.root, "previews")

            # Completed publication must not retain staging
            # hard links or incomplete staging payloads.
            tree.inventory(stage, set())

            original_evidence = verify_original(
                tree,
                originals,
                intent,
                key,
                rule,
            )

            if binding["schema"] == "contest-original-only-v1":
                try:
                    os.stat(scope.version_id, dir_fd=previews, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise StorageVerificationError("storage.unexpected_preview_directory")
                preview_evidence = {"schema": "contest-original-only-v1", **asdict(scope)}
            else:
                preview_evidence = verify_previews(
                    tree,
                    previews,
                    scope,
                    binding,
                )

            tree.inventory(stage, set())

            tree.recheck()

            return {
                "source_sha256": original_evidence["sha256"],
                "detected_content_type": (
                    intent["detected_content_type"]
                ),
                "published": original_evidence,
                "preview": preview_evidence,
            }

    except StorageVerificationError:
        raise

    except Exception:
        # Never disclose filesystem paths, raw manifests,
        # participant filenames or internal exception details.
        raise StorageVerificationError(
            "storage.verification_failed"
        ) from None
