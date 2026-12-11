from dataclasses import replace
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from reportlab.pdfgen import canvas

import package_processing as p
import pdf_validation as pdf
import preview_bundle as preview


class ProcessingTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.fixtures = tempfile.TemporaryDirectory(
            prefix="all-format-fixtures-",
            dir="/tmp",
        )

        cls.addClassCleanup(cls.fixtures.cleanup)

        root = Path(cls.fixtures.name).resolve()

        def make_pdf(name, label):

            path = root / name

            document = canvas.Canvas(
                str(path),
                pagesize=(595, 842),
            )

            for number in (1, 2):

                document.drawString(
                    40, 780,
                    "%s page %d" % (label, number),
                )

                document.showPage()

            document.save()

            return path

        cls.pdf_file = make_pdf(
            "document.pdf", "First version"
        )

        cls.replacement_pdf = make_pdf(
            "replacement.pdf", "Second version"
        )

        cls.fake_pdf = root / "fake.pdf"
        cls.fake_pdf.write_bytes(
            b"Synthetic invalid PDF"
        )

        cls.png = root / "poster.png"
        cls.jpeg = root / "poster.jpg"

        with Image.new(
            "RGB", (640, 480), "blue"
        ) as image:

            image.save(cls.png, format="PNG")
            image.save(cls.jpeg, format="JPEG")

        # Generate genuine Word documents through
        # the already qualified LibreOffice installation.

        txt = root / "lesson.txt"

        txt.write_text(
            "Synthetic lesson plan\n"
            "Learning objectives\n"
            "Exercise and conclusion\n",
            encoding="utf-8",
        )

        def convert(source, target_format, profile_name):

            profile = root / profile_name

            subprocess.run(
                [
                    "soffice",
                    "-env:UserInstallation=" +
                        profile.as_uri(),
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nofirststartwizard",
                    "--convert-to",
                    target_format,
                    "--outdir",
                    str(root),
                    str(source),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
                check=True,
            )

        convert(
            txt,
            "docx",
            "lo-profile-docx",
        )

        cls.docx = root / "lesson.docx"

        assert cls.docx.is_file()
        assert cls.docx.stat().st_size > 0

        convert(
            cls.docx,
            "doc:MS Word 97",
            "lo-profile-doc",
        )

        cls.doc = root / "lesson.doc"

        assert cls.doc.is_file()
        assert cls.doc.stat().st_size > 0

        cls.mp4 = root / "video.mp4"

        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v", "error",
                "-filter_threads", "1",
                "-f", "lavfi",
                "-i",
                "color=c=blue:s=1920x1080:r=25",
                "-t", "1",
                "-vf", "setsar=1",
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-pix_fmt", "yuv420p",
                "-threads", "1",
                "-movflags", "+faststart",
                str(cls.mp4),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=True,
        )

        print("REAL_ALL_FORMAT_FIXTURES=PASS")

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="processing-test-",
            dir="/tmp",
        )

        self.addCleanup(self.temp.cleanup)

        root = Path(self.temp.name).resolve()

        self.roots = {
            "stage_root": root / "stage",
            "object_root": root / "objects",
            "preview_root": root / "previews",
            "work_root": root / "work",
        }

        for path in self.roots.values():
            path.mkdir(mode=0o700)

        self.competition_id = str(uuid4())
        self.application_id = str(uuid4())
        self.material_id = str(uuid4())

        self.enable = patch.object(
            p, "PROCESSING_ENABLED", True
        )

        self.enable.start()
        self.addCleanup(self.enable.stop)

    def tearDown(self):

        self.assertEqual(
            list(self.roots["stage_root"].iterdir()),
            [],
        )

        self.assertEqual(
            list(self.roots["work_root"].iterdir()),
            [],
        )

    def assert_no_publication(self):

        self.assertEqual(
            list(self.roots["object_root"].iterdir()),
            [],
        )

        self.assertEqual(
            list(self.roots["preview_root"].iterdir()),
            [],
        )

    def process(
        self,
        slot,
        source,
        *,
        scan_transform=lambda value: value,
        scope_transform=lambda value: value,
    ):

        original_hash = pdf.digest(source)
        size = source.stat().st_size

        operation_id = str(uuid4())

        scope = preview.Scope(
            competition_id=self.competition_id,
            application_id=self.application_id,
            material_id=self.material_id,
            version_id=p.canonical_version_id(
                operation_id
            ),
            slot=slot,
            source_sha256=original_hash,
        )

        # Deliberately synthetic scanner evidence.
        # These tests qualify the file processor,
        # not the real malware scanner.

        scan = p.ScanEvidence(
            engine="ClamAV",
            engine_version="1.4.6",
            source_sha256=original_hash,
            source_size_bytes=size,
            scan_clean=True,
        )

        expected_type = (
            p.policy.expected_content_type(
                slot, source.name
            )
        )

        with source.open("rb") as stream:

            with p.staging.stage_upload(
                root=self.roots["stage_root"],
                slot=slot,
                filename=source.name,
                declared_size=size,
                declared_content_type=expected_type,
                expected_sha256=original_hash,
                chunks=iter(
                    lambda: stream.read(65536),
                    b"",
                ),
            ) as staged:

                result = p.process_staged(
                    staged=staged,
                    scan=scan_transform(scan),
                    scope=scope_transform(scope),
                    operation_id=operation_id,
                    **self.roots,
                )

        self.assertEqual(
            pdf.digest(source), original_hash
        )

        self.assertEqual(
            result.detected_content_type,
            expected_type,
        )

        self.verify(result)

        return result

    def verify(self, result):

        original = p.objects.resolve_verified_object(
            object_root=self.roots["object_root"],
            competition_id=result.scope.competition_id,
            application_id=result.scope.application_id,
            operation_id=result.operation_id,
            key=result.published.storage_key,
            size_bytes=result.published.size_bytes,
            checksum=result.published.sha256,
        )

        self.assertEqual(
            pdf.digest(original),
            result.scope.source_sha256,
        )

        verified = preview.verify_bundle(
            root=self.roots["preview_root"],
            scope=result.scope,
            expected_manifest_sha256=(
                result.previews.manifest_sha256
            ),
        )

        self.assertEqual(
            verified, result.previews
        )

        binding = result.preview_binding()

        self.assertEqual(
            binding["source_sha256"],
            result.published.sha256,
        )

        self.assertEqual(
            binding["version_id"],
            result.scope.version_id,
        )

        for number in range(
            1, verified.page_count + 1
        ):

            path = (
                self.roots["preview_root"] /
                result.scope.version_id /
                preview.page_name(number)
            )

            with Image.open(path) as image:

                image.load()

                self.assertEqual(
                    image.format, "PNG"
                )

    def test_pdf_slots(self):

        for slot in sorted(p.PDF_SLOTS):

            with self.subTest(slot=slot):

                result = self.process(
                    slot, self.pdf_file
                )

                self.assertEqual(
                    result.previews.page_count, 2
                )

                print("REAL_SLOT=PASS | " + slot)

    def test_real_docx(self):

        result = self.process(
            "lesson_plan", self.docx
        )

        self.assertGreater(
            result.previews.page_count, 0
        )

        print("REAL_SLOT=PASS | lesson_plan DOCX")

    def test_real_doc(self):

        result = self.process(
            "lesson_plan", self.doc
        )

        self.assertGreater(
            result.previews.page_count, 0
        )

        print("REAL_SLOT=PASS | lesson_plan DOC")

    def test_poster_png(self):

        result = self.process(
            "poster", self.png
        )

        self.assertEqual(
            result.previews.page_count, 1
        )

        print("REAL_SLOT=PASS | poster PNG")

    def test_poster_jpeg(self):

        result = self.process(
            "poster", self.jpeg
        )

        self.assertEqual(
            result.previews.page_count, 1
        )

        print("REAL_SLOT=PASS | poster JPEG")

    def test_profile_photos(self):

        for number in (1, 2, 3):

            slot = "profile_photo_%d" % number

            with self.subTest(slot=slot):

                result = self.process(
                    slot,
                    self.jpeg if number == 2
                    else self.png,
                )

                self.assertEqual(
                    result.previews.page_count, 1
                )

                print("REAL_SLOT=PASS | " + slot)

    def test_real_video(self):

        result = self.process(
            "video_profile", self.mp4
        )

        self.assertEqual(
            result.previews.page_count, 1
        )

        print("REAL_SLOT=PASS | video_profile")

    def test_missing_scan_rejected(self):

        with self.assertRaisesRegex(
            p.ProcessingError,
            "processing.scan_evidence_required",
        ):

            self.process(
                "application_form",
                self.pdf_file,
                scan_transform=lambda value: None,
            )

        self.assert_no_publication()

    def test_rejected_scan_denied(self):

        with self.assertRaisesRegex(
            p.ProcessingError,
            "processing.scan_not_approved",
        ):

            self.process(
                "application_form",
                self.pdf_file,
                scan_transform=lambda value:
                    replace(value, scan_clean=False),
            )

        self.assert_no_publication()

    def test_scan_hash_mismatch_denied(self):

        with self.assertRaisesRegex(
            p.ProcessingError,
            "processing.scan_hash_mismatch",
        ):

            self.process(
                "application_form",
                self.pdf_file,
                scan_transform=lambda value:
                    replace(
                        value,
                        source_sha256="0" * 64,
                    ),
            )

        self.assert_no_publication()

    def test_scan_size_mismatch_denied(self):

        with self.assertRaisesRegex(
            p.ProcessingError,
            "processing.scan_size_mismatch",
        ):

            self.process(
                "application_form",
                self.pdf_file,
                scan_transform=lambda value:
                    replace(
                        value,
                        source_size_bytes=1,
                    ),
            )

        self.assert_no_publication()

    def test_scope_mismatch_denied(self):

        with self.assertRaisesRegex(
            p.ProcessingError,
            "processing.scope_mismatch",
        ):

            self.process(
                "application_form",
                self.pdf_file,
                scope_transform=lambda value:
                    replace(
                        value, slot="presentation"
                    ),
            )

        self.assert_no_publication()

    def test_version_mismatch_denied(self):

        with self.assertRaisesRegex(
            p.ProcessingError,
            "processing.version_identity_mismatch",
        ):

            self.process(
                "application_form",
                self.pdf_file,
                scope_transform=lambda value:
                    replace(
                        value,
                        version_id=str(uuid4()),
                    ),
            )

        self.assert_no_publication()

    def test_invalid_pdf_no_publication(self):

        with self.assertRaises(ValueError):

            self.process(
                "application_form",
                self.fake_pdf,
            )

        self.assert_no_publication()

    def test_publication_failure_no_success_receipt(self):

        with patch.object(
            p.objects,
            "publish_object",
            side_effect=p.ProcessingError(
                "processing.synthetic_publication_failure"
            ),
        ):

            with self.assertRaisesRegex(
                p.ProcessingError,
                "processing.synthetic_publication_failure",
            ):

                self.process(
                    "application_form",
                    self.pdf_file,
                )

        # No successful original publication.
        # The preview candidate remains for reconciliation.

        self.assertEqual(
            list(self.roots["object_root"].iterdir()),
            [],
        )

        self.assertEqual(
            len(list(
                self.roots["preview_root"].iterdir()
            )),
            1,
        )

    def test_replacement_preserves_old_original_and_previews(self):

        first = self.process(
            "application_form", self.pdf_file
        )

        second = self.process(
            "application_form",
            self.replacement_pdf,
        )

        self.assertEqual(
            first.scope.material_id,
            second.scope.material_id,
        )

        self.assertNotEqual(
            first.scope.version_id,
            second.scope.version_id,
        )

        self.assertNotEqual(
            first.published.sha256,
            second.published.sha256,
        )

        self.verify(first)
        self.verify(second)
