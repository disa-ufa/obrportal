"""Contest PDF validation candidate for isolated Linux workers.

Only trusted job orchestration may call this component.
It does not authorize users, scan for malware or publish files.

Use a dedicated read-only input and private scratch directory.
Preview paths are valid only inside the returned context.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import os
import re
import resource
import signal
import stat
import subprocess
import tempfile
import time
import warnings

from PIL import Image, ImageFile


MIB = 1024 * 1024

VALIDATOR_ID = "contest-pdf-v1"

SLOT_LIMITS = {
    "application_form": (20 * MIB, 50),
    "personal_data_consent": (20 * MIB, 50),
    "nomination_protocol": (20 * MIB, 50),
    "presentation": (50 * MIB, 7),
    "interactive_instruction": (20 * MIB, 50),
}

PREVIEW_EDGE = 1600
MAX_PAGE_BYTES = 8 * MIB
MAX_PREVIEW_TOTAL = 64 * MIB
MAX_COMMAND_OUTPUT = 16 * MIB
JOB_TIMEOUT_SECONDS = 180
COMMAND_TIMEOUT_SECONDS = 30

FORBIDDEN_KEYS = frozenset((
    "/AA",
    "/OpenAction",
    "/JS",
    "/JavaScript",
    "/EmbeddedFiles",
    "/EF",
    "/AF",
    "/XFA",
    "/Collection",
    "/RichMediaContent",
    "/RichMediaSettings",
    "/3DD",
))

FORBIDDEN_NAMES = frozenset((
    "/JavaScript",
    "/Launch",
    "/GoToR",
    "/GoToE",
    "/SubmitForm",
    "/ImportData",
    "/Rendition",
    "/Movie",
    "/Sound",
    "/RichMedia",
    "/Screen",
    "/3D",
    "/EmbeddedFile",
    "/Filespec",
    "/FileAttachment",
    "/Hide",
    "/ResetForm",
    "/SetOCGState",
))


class PdfValidationError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class PdfPage:
    number: int
    path: Path
    width: int
    height: int
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class ValidatedPdf:
    validator_id: str
    source_sha256: str
    detected_content_type: str
    page_count: int
    pages: tuple


def digest(path):

    h = sha256()

    with path.open("rb") as stream:

        while True:
            data = stream.read(65536)

            if not data:
                break

            h.update(data)

    return h.hexdigest()


def check_input(source, maximum, expected_sha256):

    if (
        not isinstance(source, Path)
        or not source.is_absolute()
        or source.resolve(strict=True) != source
    ):
        raise PdfValidationError("pdf.invalid_input_path")

    info = source.lstat()

    if not stat.S_ISREG(info.st_mode):
        raise PdfValidationError("pdf.invalid_input_file")

    if not 0 < info.st_size <= maximum:
        raise PdfValidationError("pdf.file_size_exceeded")

    if (
        not isinstance(expected_sha256, str)
        or re.fullmatch(
            r"[0-9a-f]{64}",
            expected_sha256,
        ) is None
        or digest(source) != expected_sha256
    ):
        raise PdfValidationError("pdf.source_hash_mismatch")

    with source.open("rb") as stream:

        if not stream.read(8).startswith(b"%PDF-"):
            raise PdfValidationError("pdf.invalid_header")

    return info.st_size


def private_work_root(root):

    if (
        not isinstance(root, Path)
        or not root.is_absolute()
        or root.resolve(strict=True) != root
    ):
        raise PdfValidationError("pdf.invalid_work_root")

    info = root.lstat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) & 0o077
    ):
        raise PdfValidationError("pdf.work_root_not_private")

    return root


def child_limits():

    resource.setrlimit(
        resource.RLIMIT_FSIZE,
        (MAX_COMMAND_OUTPUT, MAX_COMMAND_OUTPUT),
    )

    resource.setrlimit(
        resource.RLIMIT_CORE,
        (0, 0),
    )


def run_command(
    directory,
    deadline,
    args,
    *,
    allowed=(0,),
    reject_stderr=False,
    warning_exit=None,
):

    remaining = deadline - time.monotonic()

    if remaining <= 0:
        raise PdfValidationError("pdf.job_timeout")

    timeout = min(
        COMMAND_TIMEOUT_SECONDS,
        remaining,
    )

    # Do not buffer unbounded tool output in memory.
    with tempfile.TemporaryFile(dir=directory) as out:
        with tempfile.TemporaryFile(dir=directory) as err:

            process = subprocess.Popen(
                list(map(str, args)),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                cwd=directory,
                start_new_session=True,
                preexec_fn=child_limits,
            )

            try:
                code = process.wait(timeout=timeout)

            except BaseException:

                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

                process.wait()

                raise

            out.seek(0, os.SEEK_END)
            err.seek(0, os.SEEK_END)

            if (
                out.tell() >= MAX_COMMAND_OUTPUT
                or err.tell() >= MAX_COMMAND_OUTPUT
            ):
                raise PdfValidationError(
                    "pdf.processor_output_limit"
                )

            if code == warning_exit:
                raise PdfValidationError("pdf.structure_warning")

            if code not in allowed:
                raise PdfValidationError(
                    "pdf.processor_rejected"
                )

            if reject_stderr and err.tell():
                raise PdfValidationError(
                    "pdf.processor_warning"
                )

            out.seek(0)

            return code, out.read(MAX_COMMAND_OUTPUT)


def inspect_objects(data):

    qpdf = data.get("qpdf")

    if (
        not isinstance(qpdf, list)
        or len(qpdf) != 2
        or not isinstance(qpdf[0], dict)
        or qpdf[0].get("jsonversion") != 2
        or not isinstance(qpdf[1], dict)
        or "trailer" not in qpdf[1]
    ):
        raise PdfValidationError(
            "pdf.object_contract_invalid"
        )

    objects = qpdf[1]

    if not any(
        name.startswith("obj:")
        for name in objects
    ):
        raise PdfValidationError(
            "pdf.objects_missing"
        )

    # qpdf JSON v2 uses canonical PDF names.
    # Inspect dictionaries and name values, not text strings.
    pending = [objects]

    while pending:

        value = pending.pop()

        if isinstance(value, dict):

            for key, item in value.items():

                if key in FORBIDDEN_KEYS:
                    raise PdfValidationError(
                        "pdf.active_or_embedded_content"
                    )

                pending.append(item)

            # An external stream file is not permitted.
            stream = value.get("stream")

            if isinstance(stream, dict):

                dictionary = stream.get("dict")

                if (
                    isinstance(dictionary, dict)
                    and "/F" in dictionary
                ):
                    raise PdfValidationError(
                        "pdf.external_stream"
                    )

        elif isinstance(value, list):

            pending.extend(value)

        elif isinstance(value, str):

            if value in FORBIDDEN_NAMES:
                raise PdfValidationError(
                    "pdf.active_or_embedded_content"
                )


def render_page(
    source,
    directory,
    number,
    deadline,
):

    prefix = directory / "raw"

    raw = prefix.with_suffix(".png")

    output = directory / (
        "page-%03d.png" % number
    )

    if raw.exists() or output.exists():
        raise PdfValidationError(
            "pdf.preview_path_collision"
        )

    run_command(
        directory,
        deadline,
        (
            "pdftoppm",
            "-f", number,
            "-l", number,
            "-singlefile",
            "-scale-to", PREVIEW_EDGE,
            "-png",
            source,
            prefix,
        ),
        reject_stderr=True,
    )

    if (
        not raw.is_file()
        or raw.is_symlink()
        or not 0 < raw.stat().st_size <= MAX_PAGE_BYTES
    ):
        raise PdfValidationError(
            "pdf.preview_output_invalid"
        )

    try:

        with warnings.catch_warnings():

            warnings.simplefilter(
                "error",
                Image.DecompressionBombWarning,
            )

            with Image.open(raw, formats=["PNG"]) as image:

                width, height = image.size

                if (
                    min(width, height) <= 0
                    or max(width, height) > PREVIEW_EDGE
                ):
                    raise PdfValidationError(
                        "pdf.preview_dimensions_invalid"
                    )

                image.verify()

            with Image.open(raw, formats=["PNG"]) as image:

                image.load()

                with image.convert("RGB") as converted:

                    # Re-encode pixels without original metadata.
                    with Image.new(
                        "RGB", converted.size
                    ) as clean:

                        clean.paste(converted)

                        with output.open("xb") as target:
                            clean.save(target, format="PNG")

    except PdfValidationError:
        raise

    except (
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise PdfValidationError(
            "pdf.preview_decode_failed"
        ) from None

    raw.unlink()

    size = output.stat().st_size

    if not 0 < size <= MAX_PAGE_BYTES:
        raise PdfValidationError(
            "pdf.preview_size_exceeded"
        )

    return PdfPage(
        number=number,
        path=output,
        width=width,
        height=height,
        size_bytes=size,
        sha256=digest(output),
    )


@contextmanager
def validate_pdf(
    *,
    slot,
    source,
    work_root,
    expected_sha256,
    render_previews=True,
):

    if type(render_previews) is not bool:
        raise PdfValidationError("pdf.invalid_render_mode")

    if slot not in SLOT_LIMITS:
        raise PdfValidationError("pdf.slot_not_allowed")

    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise PdfValidationError(
            "pdf.unsafe_decoder_configuration"
        )

    maximum, max_pages = SLOT_LIMITS[slot]

    initial_size = check_input(
        source,
        maximum,
        expected_sha256,
    )

    root = private_work_root(work_root)

    deadline = time.monotonic() + JOB_TIMEOUT_SECONDS

    with tempfile.TemporaryDirectory(
        prefix="pdf-job-",
        dir=root,
    ) as temporary:

        directory = Path(temporary)

        try:

            encrypted, _ = run_command(
                directory,
                deadline,
                ("qpdf", "--is-encrypted", source),
                allowed=(0, 2),
            )

            if encrypted == 0:
                raise PdfValidationError(
                    "pdf.encrypted_not_allowed"
                )

            run_command(
                directory,
                deadline,
                ("qpdf", "--check", source),
                reject_stderr=True,
                warning_exit=3,
            )

            _, count_data = run_command(
                directory,
                deadline,
                ("qpdf", "--show-npages", source),
                reject_stderr=True,
            )

            count_text = count_data.strip()

            if not re.fullmatch(
                rb"[0-9]{1,6}", count_text
            ):
                raise PdfValidationError(
                    "pdf.page_count_invalid"
                )

            count = int(count_text)

            if not 1 <= count <= max_pages:
                raise PdfValidationError(
                    "pdf.page_limit_exceeded"
                )

            _, data = run_command(
                directory,
                deadline,
                (
                    "qpdf",
                    "--json=2",
                    "--json-key=qpdf",
                    "--json-stream-data=none",
                    source,
                ),
                reject_stderr=True,
            )

            inspect_objects(json.loads(data))

            del data

            pages = []
            total = 0

            if render_previews:
                for number in range(1, count + 1):

                    page = render_page(
                        source,
                        directory,
                        number,
                        deadline,
                    )

                    total += page.size_bytes

                    if total > MAX_PREVIEW_TOTAL:
                        raise PdfValidationError(
                            "pdf.total_preview_limit"
                        )

                    pages.append(page)

            if time.monotonic() > deadline:
                raise PdfValidationError(
                    "pdf.job_timeout"
                )

            if (
                check_input(
                    source,
                    maximum,
                    expected_sha256,
                ) != initial_size
            ):
                raise PdfValidationError(
                    "pdf.original_changed"
                )

        except PdfValidationError:
            raise

        except subprocess.TimeoutExpired:
            raise PdfValidationError(
                "pdf.processor_timeout"
            ) from None

        except (
            OSError,
            ValueError,
            RecursionError,
        ):
            raise PdfValidationError(
                "pdf.invalid_or_unsupported_content"
            ) from None

        yield ValidatedPdf(
            validator_id=VALIDATOR_ID if render_previews else "contest-pdf-original-only-v1",
            source_sha256=expected_sha256,
            detected_content_type="application/pdf",
            page_count=count,
            pages=tuple(pages),
        )
