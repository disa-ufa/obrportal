"""Image validation and sanitized preview candidate.

Run in an isolated resource-limited worker before production use.
This module is not an antivirus scanner and grants no access rights.

Only internally staged files are accepted.
Original bytes are never modified.
"""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import warnings

from PIL import Image, ImageFile, ImageOps

from app.services.competition_package_policy import (
    expected_content_type,
    validate_upload_metadata,
    validate_detected_type,
)

from app.services.competition_package_staging import (
    StagedUpload,
    private_root,
)

from app.services.competition_package_objects import (
    verify_file,
)


MAX_PIXELS = 20_000_000
MAX_EDGE = 8000
PREVIEW_EDGE = 1600
MAX_PREVIEW_BYTES = 12 * 1024 * 1024

ALLOWED_SLOTS = frozenset((
    "poster",
    "profile_photo_1",
    "profile_photo_2",
    "profile_photo_3",
))

IMAGE_FORMATS = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
}

VALIDATOR_ID = "contest-image-v1"


class PackageImageError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ValidatedImage:
    validator_id: str
    source_sha256: str
    detected_content_type: str
    width: int
    height: int
    preview_width: int | None
    preview_height: int | None
    preview_content_type: str | None
    preview_sha256: str | None
    preview_bytes: bytes | None


def check_dimensions(width, height):

    if (
        width <= 0
        or height <= 0
        or width > MAX_EDGE
        or height > MAX_EDGE
    ):
        raise PackageImageError("image.dimensions_exceeded")

    if width * height > MAX_PIXELS:
        raise PackageImageError("image.pixel_limit_exceeded")


def check_image_header(image, expected):

    detected = IMAGE_FORMATS.get(image.format)

    if detected != expected:
        raise PackageImageError("image.content_type_mismatch")

    check_dimensions(*image.size)

    if (
        getattr(image, "n_frames", 1) != 1
        or getattr(image, "is_animated", False)
    ):
        raise PackageImageError("image.animation_not_allowed")

    return detected


def validate_image(*, staging_root, staged, render_previews=True):

    if type(render_previews) is not bool:
        raise PackageImageError("image.invalid_render_mode")

    if not isinstance(staged, StagedUpload):
        raise PackageImageError("image.internal_staging_required")

    if staged.slot not in ALLOWED_SLOTS:
        raise PackageImageError("image.slot_not_allowed")

    root = private_root(staging_root)
    path = staged.path

    if (
        not isinstance(path, Path)
        or path.name != "payload"
        or path.parent.parent != root
        or not path.parent.name.startswith("package-")
    ):
        raise PackageImageError("image.invalid_staging_scope")

    private_root(path.parent)

    expected = expected_content_type(
        staged.slot,
        staged.original_filename,
    )

    validate_upload_metadata(
        slot=staged.slot,
        filename=staged.original_filename,
        size_bytes=staged.size_bytes,
        declared_content_type=expected,
    )

    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise PackageImageError("image.unsafe_decoder_configuration")

    verify_file(
        path, staged.size_bytes, staged.sha256
    )

    preview = preview_width = preview_height = None

    try:

        with warnings.catch_warnings():

            warnings.simplefilter(
                "error", Image.DecompressionBombWarning
            )

            with Image.open(
                path, formats=["PNG", "JPEG"]
            ) as source:

                detected = check_image_header(
                    source, expected
                )

                width, height = source.size

                source.verify()

            # Reopen and fully decode. Header inspection alone
            # is insufficient, especially for JPEG.
            with Image.open(
                path, formats=["PNG", "JPEG"]
            ) as source:

                check_image_header(source, expected)
                source.load()

                if render_previews:
                    oriented = ImageOps.exif_transpose(source)

                    resampling = getattr(
                        Image, "Resampling", Image
                    )

                    oriented.thumbnail(
                        (PREVIEW_EDGE, PREVIEW_EDGE),
                        resampling.LANCZOS,
                    )

                    # Preserve PNG transparency. JPEG previews
                    # are converted to standard RGB.
                    mode = (
                        "RGBA"
                        if detected == "image/png"
                        else "RGB"
                    )

                    converted = oriented.convert(mode)

                    # Construct new pixels without copying EXIF,
                    # ICC profiles, text chunks or other metadata.
                    clean = Image.new(mode, converted.size)
                    clean.paste(converted)

                    preview_width, preview_height = clean.size

                    output = BytesIO()

                    clean.save(output, format="PNG")

                    preview = output.getvalue()

                    clean.close()
                    converted.close()
                    oriented.close()

    except PackageImageError:
        raise

    except (
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise PackageImageError(
            "image.invalid_or_unsafe_content"
        ) from None

    if render_previews and (
        not preview
        or len(preview) > MAX_PREVIEW_BYTES
    ):
        raise PackageImageError("image.preview_size_exceeded")

    validate_detected_type(
        slot=staged.slot,
        filename=staged.original_filename,
        detected_content_type=detected,
    )

    # Recheck original identity after processing.
    verify_file(
        path, staged.size_bytes, staged.sha256
    )

    return ValidatedImage(
        validator_id=VALIDATOR_ID if render_previews else "contest-image-original-only-v1",
        source_sha256=staged.sha256,
        detected_content_type=detected,
        width=width,
        height=height,
        preview_width=preview_width,
        preview_height=preview_height,
        preview_content_type="image/png" if render_previews else None,
        preview_sha256=sha256(preview).hexdigest() if render_previews else None,
        preview_bytes=preview,
    )
