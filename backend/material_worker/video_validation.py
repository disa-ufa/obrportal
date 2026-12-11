"""Contest MP4 validator candidate.

For a dedicated, resource-limited worker only.
The source must be an immutable job-scoped input.
This module is not a malware scanner or HTTP video service.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import signal
import stat
import struct
import subprocess
import tempfile
import time

from PIL import Image, ImageFile

import pdf_validation as pdf


MIB = 1024 * 1024
VALIDATOR_ID = "contest-video-v1"

MAX_SOURCE_BYTES = 500 * MIB
MAX_DURATION = Decimal("180")
MIN_WIDTH = 1920
MIN_HEIGHT = 1080
MAX_WIDTH = 3840
MAX_HEIGHT = 2160
MIN_FPS = Fraction(25)
MAX_FPS = Fraction(120)

PREVIEW_WIDTH = 960
PREVIEW_HEIGHT = 540
MAX_PREVIEW_BYTES = 4 * MIB
MAX_TOOL_OUTPUT = 4 * MIB
MAX_BOXES = 10000
JOB_TIMEOUT_SECONDS = 300

MP4_BRANDS = frozenset((
    b"isom", b"iso2", b"iso3", b"iso4",
    b"iso5", b"iso6", b"iso7", b"iso8",
    b"iso9", b"mp41", b"mp42",
    b"avc1", b"dash", b"M4V ", b"MSNV",
))

INPUT_OPTIONS = (
    "-protocol_whitelist", "file",
    "-f", "mov",
    "-enable_drefs", "0",
    "-use_absolute_path", "0",
)


class VideoValidationError(ValueError):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class VideoMetadata:
    width: int
    height: int
    duration: Decimal
    video_duration: Decimal
    fps: Fraction
    codec: str
    pixel_format: str
    audio_codecs: tuple
    declared_frames: int | None


@dataclass(frozen=True)
class ValidatedVideo:
    validator_id: str
    source_sha256: str
    detected_content_type: str
    metadata: VideoMetadata
    decoded_frames: int
    preview_path: Path
    preview_sha256: str
    preview_size_bytes: int
    preview_width: int
    preview_height: int


def check_input(source, expected_sha256):

    if (
        not isinstance(source, Path)
        or not source.is_absolute()
        or source.resolve(strict=True) != source
    ):
        raise VideoValidationError(
            "video.invalid_input_path"
        )

    info = source.lstat()

    if not stat.S_ISREG(info.st_mode):
        raise VideoValidationError(
            "video.invalid_input_file"
        )

    if not 0 < info.st_size <= MAX_SOURCE_BYTES:
        raise VideoValidationError(
            "video.file_size_exceeded"
        )

    if (
        not isinstance(expected_sha256, str)
        or re.fullmatch(
            r"[0-9a-f]{64}", expected_sha256
        ) is None
        or pdf.digest(source) != expected_sha256
    ):
        raise VideoValidationError(
            "video.source_hash_mismatch"
        )

    return info.st_size


def inspect_mp4_boxes(source, size):

    position = 0
    count = 0
    seen = set()

    with source.open("rb") as stream:

        while position < size:

            count += 1

            if count > MAX_BOXES:
                raise VideoValidationError(
                    "video.box_limit_exceeded"
                )

            stream.seek(position)
            header = stream.read(8)

            if len(header) != 8:
                raise VideoValidationError(
                    "video.invalid_box_structure"
                )

            length, kind = struct.unpack(
                ">I4s", header
            )

            header_size = 8

            if length == 1:

                extended = stream.read(8)

                if len(extended) != 8:
                    raise VideoValidationError(
                        "video.invalid_box_structure"
                    )

                length = struct.unpack(
                    ">Q", extended
                )[0]

                header_size = 16

            elif length == 0:

                if kind != b"mdat":
                    raise VideoValidationError(
                        "video.invalid_box_structure"
                    )

                length = size - position

            if (
                length < header_size
                or position + length > size
            ):
                raise VideoValidationError(
                    "video.invalid_box_structure"
                )

            if kind == b"ftyp":

                if (
                    b"ftyp" in seen
                    or position > 65536
                    or length > 4096
                    or length - header_size < 8
                    or (length - header_size) % 4
                ):
                    raise VideoValidationError(
                        "video.invalid_file_type_box"
                    )

                body = stream.read(
                    length - header_size
                )

                major = body[:4]

                if major not in MP4_BRANDS:
                    raise VideoValidationError(
                        "video.unsupported_mp4_brand"
                    )

            seen.add(kind)
            position += length

    if not {
        b"ftyp", b"moov", b"mdat"
    }.issubset(seen):

        raise VideoValidationError(
            "video.required_boxes_missing"
        )


def run_tool(directory, deadline, args, timeout):

    remaining = deadline - time.monotonic()

    if remaining <= 0:
        raise VideoValidationError(
            "video.job_timeout"
        )

    with tempfile.TemporaryFile(dir=directory) as out:
        with tempfile.TemporaryFile(dir=directory) as err:

            process = subprocess.Popen(
                list(map(str, args)),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                cwd=directory,
                start_new_session=True,
                preexec_fn=pdf.child_limits,
            )

            try:

                code = process.wait(
                    timeout=min(timeout, remaining)
                )

            except BaseException:

                try:
                    os.killpg(
                        process.pid, signal.SIGKILL
                    )
                except ProcessLookupError:
                    pass

                process.wait()
                raise

            out.seek(0, os.SEEK_END)
            err.seek(0, os.SEEK_END)

            if (
                out.tell() > MAX_TOOL_OUTPUT
                or err.tell() > MAX_TOOL_OUTPUT
            ):
                raise VideoValidationError(
                    "video.processor_output_limit"
                )

            if code != 0 or err.tell() != 0:

                raise VideoValidationError(
                    "video.processor_rejected"
                )

            out.seek(0)

            return out.read(MAX_TOOL_OUTPUT)


def read_metadata(source, directory, deadline):

    output = run_tool(
        directory,
        deadline,
        (
            "ffprobe",
            "-v", "error",
            "-max_alloc", "134217728",
            *INPUT_OPTIONS,
            "-show_streams",
            "-show_format",
            "-of", "json",
            source,
        ),
        timeout=30,
    )

    return json.loads(output)


def positive_duration(value):

    try:
        duration = Decimal(str(value))
    except Exception:
        raise VideoValidationError(
            "video.invalid_duration"
        ) from None

    if not duration.is_finite() or duration <= 0:

        raise VideoValidationError(
            "video.invalid_duration"
        )

    if duration > MAX_DURATION:
        raise VideoValidationError(
            "video.duration_exceeded"
        )

    return duration


def inspect_metadata(data):

    container = data.get("format", {})
    streams = data.get("streams", [])

    if "mp4" not in container.get(
        "format_name", ""
    ).split(","):

        raise VideoValidationError(
            "video.container_mismatch"
        )

    duration = positive_duration(
        container.get("duration")
    )

    videos = [
        stream for stream in streams
        if stream.get("codec_type") == "video"
    ]

    audio = [
        stream for stream in streams
        if stream.get("codec_type") == "audio"
    ]

    if len(videos) != 1:
        raise VideoValidationError(
            "video.video_stream_count"
        )

    if (
        len(audio) > 2
        or len(streams) != len(videos) + len(audio)
    ):
        raise VideoValidationError(
            "video.unsupported_streams"
        )

    video = videos[0]

    if video.get(
        "disposition", {}
    ).get("attached_pic", 0):

        raise VideoValidationError(
            "video.attached_picture_not_allowed"
        )

    width = video.get("width")
    height = video.get("height")

    if (
        type(width) is not int
        or type(height) is not int
        or width < MIN_WIDTH
        or height < MIN_HEIGHT
        or width > MAX_WIDTH
        or height > MAX_HEIGHT
    ):
        raise VideoValidationError(
            "video.resolution_outside_limits"
        )

    if (
        width * 9 != height * 16
        or video.get("sample_aspect_ratio") != "1:1"
    ):
        raise VideoValidationError(
            "video.aspect_ratio_mismatch"
        )

    rotations = [
        video.get("tags", {}).get("rotate", 0)
    ]

    for item in video.get("side_data_list", []):

        if "rotation" in item:
            rotations.append(item["rotation"])

    for rotation in rotations:

        try:
            angle = Decimal(str(rotation))
        except Exception:
            raise VideoValidationError(
                "video.rotation_invalid"
            ) from None

        if (
            not angle.is_finite()
            or angle % Decimal(360) != 0
        ):
            raise VideoValidationError(
                "video.rotation_not_allowed"
            )

    raw_fps = video.get("avg_frame_rate")

    if (
        not isinstance(raw_fps, str)
        or re.fullmatch(
            r"[0-9]{1,12}/[0-9]{1,12}",
            raw_fps
        ) is None
    ):
        raise VideoValidationError(
            "video.invalid_frame_rate"
        )

    try:
        fps = Fraction(raw_fps)
    except (ValueError, ZeroDivisionError):

        raise VideoValidationError(
            "video.invalid_frame_rate"
        ) from None

    if not MIN_FPS <= fps <= MAX_FPS:

        raise VideoValidationError(
            "video.frame_rate_outside_limits"
        )

    video_duration = positive_duration(
        video.get("duration")
    )

    declared_frames = None
    raw_frames = video.get("nb_frames")

    if raw_frames not in (None, "N/A"):

        if (
            not isinstance(raw_frames, str)
            or re.fullmatch(
                r"[0-9]{1,8}", raw_frames
            ) is None
        ):
            raise VideoValidationError(
                "video.invalid_frame_count"
            )

        declared_frames = int(raw_frames)

        if not 1 <= declared_frames <= 21600:

            raise VideoValidationError(
                "video.invalid_frame_count"
            )

    codec = video.get("codec_name")

    if (
        not isinstance(codec, str)
        or codec in ("", "unknown")
    ):
        raise VideoValidationError(
            "video.codec_unknown"
        )

    audio_codecs = tuple(
        stream.get("codec_name", "")
        for stream in audio
    )

    if any(
        name in ("", "unknown")
        for name in audio_codecs
    ):
        raise VideoValidationError(
            "video.audio_codec_unknown"
        )

    return VideoMetadata(
        width=width,
        height=height,
        duration=duration,
        video_duration=video_duration,
        fps=fps,
        codec=codec,
        pixel_format=video.get("pix_fmt", ""),
        audio_codecs=audio_codecs,
        declared_frames=declared_frames,
    )


def decode_complete(
    source,
    directory,
    deadline,
    metadata,
):

    output = run_tool(
        directory,
        deadline,
        (
            "ffmpeg",
            "-nostdin",
            "-v", "error",
            "-xerror",
            "-max_alloc", "134217728",
            "-progress", "pipe:1",
            "-nostats",
            "-filter_threads", "1",
            "-threads", "1",
            "-err_detect", "explode",
            *INPUT_OPTIONS,
            "-noautorotate",
            "-i", source,
            "-map", "0:v:0",
            "-map", "0:a?",
            "-fps_mode", "passthrough",
            "-threads", "1",
            "-f", "null",
            "-",
        ),
        timeout=240,
    )

    text = output.decode(
        "ascii", errors="strict"
    )

    if "progress=end" not in text.splitlines():

        raise VideoValidationError(
            "video.incomplete_decode"
        )

    frames = re.findall(
        r"(?m)^frame=\s*(\d+)\s*$",
        text,
    )

    if not frames:
        raise VideoValidationError(
            "video.decoded_frames_missing"
        )

    count = int(frames[-1])

    if not 1 <= count <= 21600:
        raise VideoValidationError(
            "video.decoded_frame_count_invalid"
        )

    if (
        metadata.declared_frames is not None
        and count != metadata.declared_frames
    ):
        raise VideoValidationError(
            "video.decoded_frame_count_mismatch"
        )

    # Small tolerance for duration rounding.
    if (
        Decimal(count) + Decimal("0.01")
        < metadata.video_duration * Decimal(25)
    ):
        raise VideoValidationError(
            "video.decoded_frame_rate_too_low"
        )

    return count


def render_preview(source, directory, deadline):

    raw = directory / "frame-raw.png"
    output = directory / "preview.png"

    run_tool(
        directory,
        deadline,
        (
            "ffmpeg",
            "-nostdin",
            "-v", "error",
            "-xerror",
            "-max_alloc", "134217728",
            "-filter_threads", "1",
            "-threads", "1",
            *INPUT_OPTIONS,
            "-noautorotate",
            "-i", source,
            "-map", "0:v:0",
            "-an", "-sn", "-dn",
            "-frames:v", "1",
            "-vf", "scale=960:540",
            "-map_metadata", "-1",
            "-c:v", "png",
            "-threads", "1",
            "-f", "image2",
            "-update", "1",
            raw,
        ),
        timeout=30,
    )

    if (
        not raw.is_file()
        or raw.is_symlink()
        or not 0 < raw.stat().st_size
            <= MAX_PREVIEW_BYTES
    ):
        raise VideoValidationError(
            "video.preview_output_invalid"
        )

    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise VideoValidationError(
            "video.unsafe_decoder_configuration"
        )

    with Image.open(raw, formats=["PNG"]) as image:

        if image.size != (
            PREVIEW_WIDTH, PREVIEW_HEIGHT
        ):
            raise VideoValidationError(
                "video.preview_dimensions_invalid"
            )

        image.load()

        with image.convert("RGB") as pixels:

            with Image.new(
                "RGB", pixels.size
            ) as clean:

                clean.paste(pixels)

                with output.open("xb") as target:
                    clean.save(target, format="PNG")

    raw.unlink()

    if not 0 < output.stat().st_size <= MAX_PREVIEW_BYTES:

        raise VideoValidationError(
            "video.preview_size_exceeded"
        )

    return output


@contextmanager
def validate_video(
    *,
    slot,
    source,
    work_root,
    expected_sha256,
):

    if slot != "video_profile":
        raise VideoValidationError(
            "video.slot_not_allowed"
        )

    initial_size = check_input(
        source, expected_sha256
    )

    inspect_mp4_boxes(
        source, initial_size
    )

    root = pdf.private_work_root(work_root)
    deadline = time.monotonic() + JOB_TIMEOUT_SECONDS

    with tempfile.TemporaryDirectory(
        prefix="video-job-",
        dir=root,
    ) as temporary:

        directory = Path(temporary)

        try:

            metadata = inspect_metadata(
                read_metadata(
                    source, directory, deadline
                )
            )

            frames = decode_complete(
                source,
                directory,
                deadline,
                metadata,
            )

            preview = render_preview(
                source,
                directory,
                deadline,
            )

            if check_input(
                source, expected_sha256
            ) != initial_size:

                raise VideoValidationError(
                    "video.original_changed"
                )

            if time.monotonic() > deadline:
                raise VideoValidationError(
                    "video.job_timeout"
                )

        except VideoValidationError:
            raise

        except subprocess.TimeoutExpired:

            raise VideoValidationError(
                "video.processor_timeout"
            ) from None

        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            ArithmeticError,
            struct.error,
        ):

            raise VideoValidationError(
                "video.invalid_or_unsupported_content"
            ) from None

        yield ValidatedVideo(
            validator_id=VALIDATOR_ID,
            source_sha256=expected_sha256,
            detected_content_type="video/mp4",
            metadata=metadata,
            decoded_frames=frames,
            preview_path=preview,
            preview_sha256=pdf.digest(preview),
            preview_size_bytes=preview.stat().st_size,
            preview_width=PREVIEW_WIDTH,
            preview_height=PREVIEW_HEIGHT,
        )
