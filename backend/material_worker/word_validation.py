"""Contest Word validation candidate.

For dedicated isolated workers only.
Input must be an immutable job-scoped file.
Never execute in the main API process.
No malware verdict is produced by this module.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
import zipfile

import olefile
from defusedxml import ElementTree as SafeXML

import pdf_validation as pdf


MIB = 1024 * 1024

VALIDATOR_ID = "contest-word-v1"

MAX_SOURCE_BYTES = 50 * MIB
MAX_ARCHIVE_BYTES = 200 * MIB
MAX_XML_BYTES = 8 * MIB
MAX_ARCHIVE_ENTRIES = 2000

# Existing bounded PDF command runner limits each
# output file to 16 MiB. Keep this explicit.
MAX_CONVERTED_PDF_BYTES = 16 * MIB

MAX_CONVERSION_SECONDS = 30

MIME_TYPES = {
    ".doc": "application/msword",
    ".docx": (
        "application/vnd.openxmlformats-officedocument"
        ".wordprocessingml.document"
    ),
}

MAIN_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument"
    ".wordprocessingml.document.main+xml"
)

OLE_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")

FORBIDDEN_FIELD = re.compile(
    r"\b(DDEAUTO|DDE|INCLUDETEXT|INCLUDEPICTURE|"
    r"LINK|MACROBUTTON|AUTOTEXT|RD)\b",
    re.IGNORECASE,
)

PROFILE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
 <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
  <prop oor:name="MacroSecurityLevel" oor:op="fuse">
   <value>3</value>
  </prop>
  <prop oor:name="DisableMacrosExecution" oor:op="fuse">
   <value>true</value>
  </prop>
  <prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse">
   <value>true</value>
  </prop>
 </item>
</oor:items>
"""


class WordValidationError(ValueError):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ValidatedWord:
    validator_id: str
    source_sha256: str
    detected_content_type: str
    converted_pdf_sha256: str
    page_count: int
    pages: tuple


def check_input(source, extension, expected_sha256):

    if (
        extension not in MIME_TYPES
        or not isinstance(source, Path)
        or not source.is_absolute()
        or source.resolve(strict=True) != source
    ):
        raise WordValidationError("word.invalid_input")

    info = source.lstat()

    if not stat.S_ISREG(info.st_mode):
        raise WordValidationError("word.invalid_input_file")

    if not 0 < info.st_size <= MAX_SOURCE_BYTES:
        raise WordValidationError("word.file_size_exceeded")

    if (
        not isinstance(expected_sha256, str)
        or re.fullmatch(
            r"[0-9a-f]{64}", expected_sha256
        ) is None
        or pdf.digest(source) != expected_sha256
    ):
        raise WordValidationError("word.source_hash_mismatch")

    with source.open("rb") as stream:
        signature = stream.read(8)

    if extension == ".doc":

        if signature != OLE_SIGNATURE:
            raise WordValidationError(
                "word.format_mismatch"
            )

    else:

        if not signature.startswith(b"PK\x03\x04"):
            raise WordValidationError(
                "word.format_mismatch"
            )

    return info.st_size


def archive_name(info):

    name = info.filename
    trimmed = name.rstrip("/")

    if (
        not trimmed
        or name.startswith("/")
        or "\\" in name
        or ":" in name
        or any(
            part in ("", ".", "..")
            for part in trimmed.split("/")
        )
        or any(ord(char) < 32 for char in name)
    ):
        raise WordValidationError(
            "word.unsafe_archive_path"
        )

    mode = (info.external_attr >> 16) & 0xFFFF
    kind = stat.S_IFMT(mode)

    if kind not in (
        0, stat.S_IFREG, stat.S_IFDIR
    ):
        raise WordValidationError(
            "word.unsafe_archive_entry"
        )

    return trimmed.casefold()


def reject_active_part(name):

    components = name.split("/")

    if (
        any(
            part in (
                "activex", "embeddings",
                "macros", "scripts"
            )
            for part in components
        )
        or "vbaproject" in name
        or "vbadata" in name
        or "customui" in components
    ):
        raise WordValidationError(
            "word.active_or_embedded_content"
        )


def check_relationship(element):

    kind = element.get("Type", "").rsplit(
        "/", 1
    )[-1].casefold()

    target = element.get("Target", "")
    target_mode = element.get("TargetMode", "")

    if kind in (
        "attachedtemplate",
        "oleobject",
        "package",
        "control",
        "altchunk",
        "afchunk",
        "vbaproject",
        "externallink",
    ):
        raise WordValidationError(
            "word.active_or_embedded_content"
        )

    if target_mode not in (
        "", "Internal", "External"
    ):
        raise WordValidationError(
            "word.invalid_relationship"
        )

    if target_mode == "External":

        try:

            uri = urlsplit(target)

            safe = (
                kind == "hyperlink"
                and uri.scheme.lower() == "https"
                and bool(uri.hostname)
                and uri.username is None
                and uri.password is None
                and "\\" not in target
                and not any(
                    ord(char) < 32 for char in target
                )
            )

        except ValueError:
            safe = False

        if not safe:
            raise WordValidationError(
                "word.external_relationship_denied"
            )


def inspect_xml(name, data):

    try:

        root = SafeXML.fromstring(
            data,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )

    except Exception as exc:

        if isinstance(exc, MemoryError):
            raise

        raise WordValidationError(
            "word.unsafe_or_invalid_xml"
        ) from None

    main_type_found = False
    field_parts = []

    for element in root.iter():

        local = element.tag.rsplit(
            "}", 1
        )[-1]

        if local in (
            "altChunk", "object", "control",
            "attachedTemplate",
        ):
            raise WordValidationError(
                "word.active_or_embedded_content"
            )

        if name.endswith(".rels"):

            if local == "Relationship":
                check_relationship(element)

        if local == "instrText":

            field_parts.append(element.text or "")

        if local == "fldSimple":

            for key, value in element.attrib.items():

                if key.rsplit("}", 1)[-1] == "instr":

                    if FORBIDDEN_FIELD.search(value):
                        raise WordValidationError(
                            "word.active_field_denied"
                        )

        if name == "[content_types].xml":

            content_type = element.get(
                "ContentType", ""
            )

            lowered = content_type.casefold()

            if any(
                item in lowered
                for item in (
                    "macroenabled",
                    "vbaproject",
                    "activex",
                    "oleobject",
                )
            ):
                raise WordValidationError(
                    "word.active_or_embedded_content"
                )

            if (
                element.get("PartName") ==
                    "/word/document.xml"
                and content_type == MAIN_CONTENT_TYPE
            ):
                main_type_found = True

    if FORBIDDEN_FIELD.search(
        "".join(field_parts)
    ):
        raise WordValidationError(
            "word.active_field_denied"
        )

    if (
        name == "[content_types].xml"
        and not main_type_found
    ):
        raise WordValidationError(
            "word.main_content_type_invalid"
        )


def inspect_docx(source):

    try:

        with zipfile.ZipFile(source) as archive:

            entries = archive.infolist()

            if not 0 < len(entries) <= MAX_ARCHIVE_ENTRIES:
                raise WordValidationError(
                    "word.archive_entry_limit"
                )

            names = set()
            total = 0

            for info in entries:

                name = archive_name(info)

                if name in names:
                    raise WordValidationError(
                        "word.duplicate_archive_entry"
                    )

                names.add(name)

                reject_active_part(name)

                if info.flag_bits & 1:
                    raise WordValidationError(
                        "word.encrypted_not_allowed"
                    )

                if info.compress_type not in (
                    zipfile.ZIP_STORED,
                    zipfile.ZIP_DEFLATED,
                ):
                    raise WordValidationError(
                        "word.unsupported_compression"
                    )

                total += info.file_size

                if total > MAX_ARCHIVE_BYTES:
                    raise WordValidationError(
                        "word.expanded_size_exceeded"
                    )

                if (
                    name.endswith((".xml", ".rels"))
                    and info.file_size > MAX_XML_BYTES
                ):
                    raise WordValidationError(
                        "word.xml_size_exceeded"
                    )

            required = {
                "[content_types].xml",
                "_rels/.rels",
                "word/document.xml",
            }

            if not required.issubset(names):
                raise WordValidationError(
                    "word.required_parts_missing"
                )

            expanded = 0

            for info in entries:

                if info.is_dir():
                    continue

                name = archive_name(info)

                is_xml = name.endswith(
                    (".xml", ".rels")
                )

                data = bytearray() if is_xml else None

                received = 0

                with archive.open(info) as stream:

                    while True:

                        block = stream.read(65536)

                        if not block:
                            break

                        received += len(block)
                        expanded += len(block)

                        if (
                            received > info.file_size
                            or expanded > MAX_ARCHIVE_BYTES
                        ):
                            raise WordValidationError(
                                "word.expanded_size_exceeded"
                            )

                        if is_xml:

                            data.extend(block)

                            if len(data) > MAX_XML_BYTES:
                                raise WordValidationError(
                                    "word.xml_size_exceeded"
                                )

                if received != info.file_size:
                    raise WordValidationError(
                        "word.archive_size_mismatch"
                    )

                if is_xml:

                    inspect_xml(name, bytes(data))

    except WordValidationError:
        raise

    except (
        OSError,
        ValueError,
        RuntimeError,
        zipfile.BadZipFile,
    ):
        raise WordValidationError(
            "word.invalid_docx"
        ) from None


def inspect_doc(source):

    try:

        with olefile.OleFileIO(
            str(source),
            raise_defects=olefile.DEFECT_INCORRECT,
        ) as compound:

            entries = compound.listdir(
                streams=True,
                storages=True,
            )

            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise WordValidationError(
                    "word.ole_entry_limit"
                )

            for entry in entries:

                for component in entry:

                    name = component.casefold().lstrip(
                        "\x01\x02\x03"
                    )

                    if name in (
                        "encryptioninfo",
                        "encryptedpackage",
                    ):
                        raise WordValidationError(
                            "word.encrypted_not_allowed"
                        )

                    if (
                        name in (
                            "macros",
                            "vba",
                            "objectpool",
                            "activex",
                            "ole10native",
                        )
                        or name.startswith(
                            "_vba_project"
                        )
                    ):
                        raise WordValidationError(
                            "word.active_or_embedded_content"
                        )

            if not compound.exists("WordDocument"):
                raise WordValidationError(
                    "word.main_stream_missing"
                )

            with compound.openstream(
                "WordDocument"
            ) as stream:

                header = stream.read(32)

            if len(header) < 32:
                raise WordValidationError(
                    "word.invalid_fib"
                )

            identifier = struct.unpack_from(
                "<H", header, 0
            )[0]

            flags = struct.unpack_from(
                "<H", header, 10
            )[0]

            if identifier != 0xA5EC:
                raise WordValidationError(
                    "word.invalid_fib"
                )

            if flags & (0x0100 | 0x8000):
                raise WordValidationError(
                    "word.encrypted_not_allowed"
                )

            if flags & 0x0001:
                raise WordValidationError(
                    "word.template_not_allowed"
                )

            table = (
                "1Table" if flags & 0x0200
                else "0Table"
            )

            if not compound.exists(table):
                raise WordValidationError(
                    "word.table_stream_missing"
                )

    except WordValidationError:
        raise

    except (
        OSError,
        ValueError,
        struct.error,
    ):
        raise WordValidationError(
            "word.invalid_doc"
        ) from None


def convert_to_pdf(source, directory, extension):

    profile = directory / "office-profile"

    profile_user = profile / "user"

    profile_user.mkdir(
        mode=0o700,
        parents=True,
    )

    configuration = (
        profile_user / "registrymodifications.xcu"
    )

    configuration.write_text(
        PROFILE_XML,
        encoding="utf-8",
    )

    input_dir = directory / "input"
    input_dir.mkdir(mode=0o700)

    converted_dir = directory / "converted"
    converted_dir.mkdir(mode=0o700)

    # LibreOffice receives a private copy and fixed name.
    local_input = input_dir / ("lesson" + extension)

    shutil.copyfile(source, local_input)
    local_input.chmod(0o400)

    if pdf.digest(local_input) != pdf.digest(source):
        raise WordValidationError(
            "word.conversion_input_mismatch"
        )

    deadline = (
        time.monotonic() +
        MAX_CONVERSION_SECONDS
    )

    pdf.run_command(
        directory,
        deadline,
        (
            "libreoffice",
            "-env:UserInstallation=" + profile.as_uri(),
            "--headless",
            "--nologo",
            "--nodefault",
            "--norestore",
            "--convert-to",
            "pdf:writer_pdf_Export",
            "--outdir",
            converted_dir,
            local_input,
        ),
    )

    result = converted_dir / "lesson.pdf"

    if (
        not result.is_file()
        or result.is_symlink()
        or not 0 < result.stat().st_size
            <= MAX_CONVERTED_PDF_BYTES
    ):
        raise WordValidationError(
            "word.conversion_output_invalid"
        )

    return result


@contextmanager
def validate_word(
    *,
    slot,
    source,
    extension,
    work_root,
    expected_sha256,
    render_previews=True,
):

    if type(render_previews) is not bool:
        raise WordValidationError("word.invalid_render_mode")

    if slot != "lesson_plan":
        raise WordValidationError(
            "word.slot_not_allowed"
        )

    original_size = check_input(
        source,
        extension,
        expected_sha256,
    )

    root = pdf.private_work_root(work_root)

    with tempfile.TemporaryDirectory(
        prefix="word-job-",
        dir=root,
    ) as temporary:

        directory = Path(temporary)

        try:

            if extension == ".docx":
                inspect_docx(source)
            else:
                inspect_doc(source)

            converted = convert_to_pdf(
                source,
                directory,
                extension,
            )

            converted_sha256 = pdf.digest(converted)

            if check_input(
                source,
                extension,
                expected_sha256,
            ) != original_size:

                raise WordValidationError(
                    "word.original_changed"
                )

        except WordValidationError:
            raise

        except subprocess.TimeoutExpired:
            raise WordValidationError(
                "word.conversion_timeout"
            ) from None

        except (
            OSError,
            ValueError,
        ):
            raise WordValidationError(
                "word.validation_or_conversion_failed"
            ) from None

        # Internal rendering budget only.
        # This does not change the contest slot.
        with pdf.validate_pdf(
            slot="application_form",
            source=converted,
            work_root=directory,
            expected_sha256=converted_sha256,
            render_previews=render_previews,
        ) as preview:

            yield ValidatedWord(
                validator_id=VALIDATOR_ID if render_previews else "contest-word-original-only-v1",
                source_sha256=expected_sha256,
                detected_content_type=MIME_TYPES[extension],
                converted_pdf_sha256=converted_sha256,
                page_count=preview.page_count,
                pages=preview.pages,
            )
