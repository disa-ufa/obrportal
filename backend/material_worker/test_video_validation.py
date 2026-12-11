from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import pdf_validation as pdf
import video_validation as v


class VideoValidationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.temp = tempfile.TemporaryDirectory(
            prefix="video-fixtures-",
            dir="/tmp",
        )

        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name).resolve()

        for name, resolution, fps in (
            ("valid", "1920x1080", 25),
            ("low", "1280x720", 25),
            ("slow", "1920x1080", 24),
            ("aspect", "1920x1200", 25),
        ):

            output = cls.root / (name + ".mp4")

            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v", "error",
                    "-filter_threads", "1",
                    "-f", "lavfi",
                    "-i",
                    "color=c=blue:s=" +
                    resolution + ":r=" + str(fps),
                    "-f", "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=48000",
                    "-t", "1",
                    "-c:v", "libx264",
                    "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p",
                    "-threads", "1",
                    "-c:a", "aac",
                    "-movflags", "+faststart",
                    output,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
                check=True,
            )

            setattr(cls, name, output)

    def setUp(self):

        self.case = tempfile.TemporaryDirectory(
            prefix="video-test-",
            dir="/tmp",
        )

        self.addCleanup(self.case.cleanup)

        self.directory = Path(
            self.case.name
        ).resolve()

        self.work = self.directory / "work"
        self.work.mkdir(mode=0o700)

    def tearDown(self):

        self.assertEqual(list(self.work.iterdir()), [])

    def validate(self, source, **changes):

        args = {
            "slot": "video_profile",
            "source": source,
            "work_root": self.work,
            "expected_sha256": pdf.digest(source),
        }

        args.update(changes)

        return v.validate_video(**args)

    def denied(self, source, code, **changes):

        checksum = pdf.digest(source)

        with self.assertRaisesRegex(
            v.VideoValidationError,
            code,
        ):

            with self.validate(
                source, **changes
            ):

                self.fail("Forbidden video accepted")

        self.assertEqual(
            pdf.digest(source), checksum
        )

        self.assertEqual(
            list(self.work.iterdir()), []
        )

    def metadata_fixture(self):

        # Synthetic metadata for numerical boundaries.
        # This is not a real 180-second video.

        return {
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                "duration": "180.000000",
            },
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                    "sample_aspect_ratio": "1:1",
                    "avg_frame_rate": "25/1",
                    "duration": "180.000000",
                    "nb_frames": "4500",
                    "pix_fmt": "yuv420p",
                    "disposition": {
                        "attached_pic": 0
                    },
                }
            ],
        }

    def test_real_mp4_decode_and_preview(self):

        checksum = pdf.digest(self.valid)

        with self.validate(self.valid) as result:

            self.assertEqual(
                result.source_sha256, checksum
            )

            self.assertEqual(
                result.detected_content_type,
                "video/mp4"
            )

            self.assertEqual(
                (
                    result.metadata.width,
                    result.metadata.height,
                ),
                (1920, 1080),
            )

            self.assertEqual(
                result.metadata.fps,
                Fraction(25),
            )

            self.assertEqual(
                result.metadata.duration,
                Decimal("1.000000"),
            )

            self.assertEqual(
                result.decoded_frames, 25
            )

            self.assertEqual(
                result.metadata.audio_codecs,
                ("aac",),
            )

            self.assertEqual(
                pdf.digest(result.preview_path),
                result.preview_sha256,
            )

            with Image.open(
                result.preview_path
            ) as preview:

                preview.load()

                self.assertEqual(
                    preview.format, "PNG"
                )

                self.assertEqual(
                    preview.size, (960, 540)
                )

                self.assertNotIn(
                    "exif", preview.info
                )

            path = result.preview_path

        self.assertFalse(path.exists())

        self.assertEqual(
            pdf.digest(self.valid), checksum
        )

    def test_low_resolution_denied(self):

        self.denied(
            self.low,
            "video.resolution_outside_limits",
        )

    def test_24_fps_denied(self):

        self.denied(
            self.slow,
            "video.frame_rate_outside_limits",
        )

    def test_wrong_aspect_denied(self):

        self.denied(
            self.aspect,
            "video.aspect_ratio_mismatch",
        )

    def test_fake_mp4_denied(self):

        path = self.directory / "fake.mp4"

        path.write_bytes(b"Not a video file")

        self.denied(
            path,
            "video.invalid_box_structure",
        )

    def test_truncated_mp4_denied(self):

        path = self.directory / "broken.mp4"

        data = self.valid.read_bytes()

        path.write_bytes(
            data[:len(data) // 2]
        )

        self.denied(
            path,
            "video.invalid_box_structure|"
            "video.processor_rejected|"
            "video.required_boxes_missing",
        )

    def test_wrong_hash_denied(self):

        self.denied(
            self.valid,
            "video.source_hash_mismatch",
            expected_sha256="0" * 64,
        )

    def test_wrong_slot_denied(self):

        self.denied(
            self.valid,
            "video.slot_not_allowed",
            slot="poster",
        )

    def test_quicktime_brand_denied(self):

        path = self.directory / "quicktime.mp4"

        data = bytearray(
            self.valid.read_bytes()
        )

        self.assertEqual(
            data[4:8], b"ftyp"
        )

        data[8:12] = b"qt  "

        path.write_bytes(data)

        self.denied(
            path,
            "video.unsupported_mp4_brand",
        )

    def test_duration_boundary(self):

        data = self.metadata_fixture()

        accepted = v.inspect_metadata(data)

        self.assertEqual(
            accepted.duration,
            Decimal(180),
        )

        changed = deepcopy(data)

        changed["format"]["duration"] = "180.001"

        with self.assertRaisesRegex(
            v.VideoValidationError,
            "video.duration_exceeded",
        ):
            v.inspect_metadata(changed)

    def test_rotation_denied(self):

        data = self.metadata_fixture()

        data["streams"][0]["side_data_list"] = [
            {"rotation": 90}
        ]

        with self.assertRaisesRegex(
            v.VideoValidationError,
            "video.rotation_not_allowed",
        ):
            v.inspect_metadata(data)

    def test_no_video_stream_denied(self):

        data = self.metadata_fixture()

        data["streams"] = [
            {"codec_type": "audio"}
        ]

        with self.assertRaisesRegex(
            v.VideoValidationError,
            "video.video_stream_count",
        ):
            v.inspect_metadata(data)

    def test_extra_stream_denied(self):

        data = self.metadata_fixture()

        data["streams"].append(
            {"codec_type": "data"}
        )

        with self.assertRaisesRegex(
            v.VideoValidationError,
            "video.unsupported_streams",
        ):
            v.inspect_metadata(data)

    def test_failed_preview_cleanup(self):

        def fail(source, directory, deadline):

            (directory / "partial.png").write_bytes(
                b"partial"
            )

            raise v.VideoValidationError(
                "video.synthetic_preview_failure"
            )

        with patch.object(
            v, "render_preview", side_effect=fail
        ):

            self.denied(
                self.valid,
                "video.synthetic_preview_failure",
            )

    def test_failed_decode_cleanup(self):

        def fail(*args):

            raise v.VideoValidationError(
                "video.synthetic_decode_failure"
            )

        with patch.object(
            v, "decode_complete", side_effect=fail
        ):

            self.denied(
                self.valid,
                "video.synthetic_decode_failure",
            )

    def test_source_size_limit(self):

        with patch.object(
            v, "MAX_SOURCE_BYTES", 100
        ):

            self.denied(
                self.valid,
                "video.file_size_exceeded",
            )
