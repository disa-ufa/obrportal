from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from reportlab.pdfgen import canvas

import pdf_validation as v


class PdfValidationTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="mat4a2c-",
            dir="/tmp",
        )

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name).resolve()

        self.work = self.root / "work"
        self.work.mkdir(mode=0o700)

    def tearDown(self):

        self.assertEqual(list(self.work.iterdir()), [])

    def make_pdf(
        self,
        pages=1,
        link=False,
        name="original.pdf",
    ):

        path = self.root / name

        document = canvas.Canvas(
            str(path),
            pagesize=(595, 842),
        )

        for number in range(1, pages + 1):

            document.drawString(
                40, 780,
                "OBRPORTAL synthetic page %d" % number,
            )

            if link:

                document.linkURL(
                    "https://example.org/",
                    (40, 730, 200, 760),
                    relative=0,
                )

            document.showPage()

        document.save()

        return path

    def make_action_pdf(
        self,
        action,
        name="action.pdf",
    ):

        # Minimal synthetic PDF with an annotation action.
        path = self.root / name

        content = b"q\nQ\n"

        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (
                b"<< /Type /Page /Parent 2 0 R "
                b"/MediaBox [0 0 595 842] "
                b"/Resources << >> "
                b"/Contents 4 0 R /Annots [5 0 R] >>"
            ),
            (
                b"<< /Length 4 >>\nstream\n"
                + content
                + b"endstream"
            ),
            (
                b"<< /Type /Annot /Subtype /Link "
                b"/Rect [10 10 40 40] /A "
                + action
                + b" >>"
            ),
        ]

        data = bytearray(b"%PDF-1.5\n")
        offsets = [0]

        for number, item in enumerate(objects, 1):

            offsets.append(len(data))

            data.extend(
                ("%d 0 obj\n" % number).encode()
                + item
                + b"\nendobj\n"
            )

        xref = len(data)

        data.extend(
            ("xref\n0 %d\n" % len(offsets)).encode()
        )

        data.extend(b"0000000000 65535 f \n")

        for offset in offsets[1:]:

            data.extend(
                ("%010d 00000 n \n" % offset).encode()
            )

        data.extend(
            (
                "trailer\n"
                "<< /Size %d /Root 1 0 R >>\n"
                "startxref\n%d\n%%%%EOF\n"
                % (len(offsets), xref)
            ).encode()
        )

        path.write_bytes(data)

        subprocess.run(
            ["qpdf", "--check", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=True,
            timeout=30,
        )

        return path

    def validate(
        self,
        source,
        slot="application_form",
        **changes,
    ):

        arguments = {
            "slot": slot,
            "source": source,
            "work_root": self.work,
            "expected_sha256": v.digest(source),
        }

        arguments.update(changes)

        return v.validate_pdf(**arguments)

    def denied(self, path, code, **changes):

        with self.assertRaisesRegex(
            v.PdfValidationError,
            code,
        ):

            with self.validate(path, **changes):

                self.fail("Forbidden PDF accepted")

        self.assertEqual(list(self.work.iterdir()), [])

    def qpdf(self, *args):

        subprocess.run(
            ["qpdf", *map(str, args)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=30,
            check=True,
        )

    def test_real_pdf_preview_and_original(self):

        path = self.make_pdf(pages=2)

        original = v.digest(path)

        with self.validate(path) as result:

            self.assertEqual(result.page_count, 2)
            self.assertEqual(result.source_sha256, original)

            self.assertEqual(
                [page.number for page in result.pages],
                [1, 2],
            )

            files = [page.path for page in result.pages]

            for page in result.pages:

                self.assertEqual(
                    page.sha256,
                    v.digest(page.path),
                )

                with Image.open(page.path) as image:

                    image.load()

                    self.assertEqual(image.format, "PNG")
                    self.assertEqual(image.mode, "RGB")

                    self.assertLessEqual(
                        max(image.size),
                        1600,
                    )

                    self.assertNotIn("exif", image.info)
                    self.assertNotIn("icc_profile", image.info)

        self.assertEqual(v.digest(path), original)

        for file in files:
            self.assertFalse(file.exists())

    def test_all_five_pdf_slots(self):

        path = self.make_pdf()

        self.assertEqual(len(v.SLOT_LIMITS), 5)

        for slot in v.SLOT_LIMITS:

            with self.subTest(slot=slot):

                with self.validate(path, slot=slot) as result:

                    self.assertEqual(result.page_count, 1)

    def test_seven_page_presentation(self):

        path = self.make_pdf(pages=7)

        with self.validate(
            path,
            slot="presentation",
        ) as result:

            self.assertEqual(result.page_count, 7)
            self.assertEqual(len(result.pages), 7)

    def test_eight_page_presentation_denied(self):

        path = self.make_pdf(pages=8)

        self.denied(
            path,
            "pdf.page_limit_exceeded",
            slot="presentation",
        )

    def test_51_page_document_denied(self):

        path = self.make_pdf(pages=51)

        self.denied(
            path,
            "pdf.page_limit_exceeded",
        )

    def test_encrypted_pdf_denied(self):

        original = self.make_pdf()

        encrypted = self.root / "encrypted.pdf"

        self.qpdf(
            "--encrypt",
            "synthetic-password",
            "synthetic-owner",
            "256",
            "--",
            original,
            encrypted,
        )

        self.denied(
            encrypted,
            "pdf.encrypted_not_allowed",
        )

    def test_fake_pdf_denied(self):

        path = self.root / "fake.pdf"

        path.write_bytes(b"Not a PDF")

        self.denied(path, "pdf.invalid_header")

    def test_damaged_pdf_denied(self):

        path = self.make_pdf()

        data = path.read_bytes()

        path.write_bytes(data[:len(data) // 2])

        self.denied(
            path,
            "pdf.processor_rejected|pdf.processor_warning|pdf.structure_warning",
        )

    def test_javascript_denied(self):

        path = self.make_action_pdf(
            b"<< /S /JavaScript /JS () >>"
        )

        self.denied(
            path,
            "pdf.active_or_embedded_content",
        )

    def test_encoded_name_in_object_stream_denied(self):

        original = self.make_action_pdf(
            b"<< /S /J#61vaScript /JS () >>"
        )

        compressed = self.root / "compressed.pdf"

        self.qpdf(
            "--object-streams=generate",
            original,
            compressed,
        )

        self.denied(
            compressed,
            "pdf.active_or_embedded_content",
        )

    def test_embedded_attachment_denied(self):

        original = self.make_pdf()

        attachment = self.root / "synthetic.txt"

        attachment.write_text(
            "Synthetic attachment",
            encoding="utf-8",
        )

        output = self.root / "attachment.pdf"

        self.qpdf(
            original,
            "--add-attachment",
            attachment,
            "--",
            output,
        )

        self.denied(
            output,
            "pdf.active_or_embedded_content",
        )

    def test_launch_action_denied(self):

        path = self.make_action_pdf(
            b"<< /S /Launch /F (synthetic.txt) >>"
        )

        self.denied(
            path,
            "pdf.active_or_embedded_content",
        )

    def test_ordinary_https_link_allowed(self):

        path = self.make_pdf(link=True)

        with self.validate(path) as result:

            self.assertEqual(result.page_count, 1)

    def test_wrong_source_hash_denied(self):

        path = self.make_pdf()

        self.denied(
            path,
            "pdf.source_hash_mismatch",
            expected_sha256="0" * 64,
        )

    def test_unknown_slot_denied(self):

        path = self.make_pdf()

        self.denied(
            path,
            "pdf.slot_not_allowed",
            slot="unknown",
        )

    def test_partial_preview_cleanup(self):

        path = self.make_pdf(pages=2)

        real_render = v.render_page

        def fail_second(
            source,
            directory,
            number,
            deadline,
        ):

            if number == 2:

                raise v.PdfValidationError(
                    "pdf.synthetic_render_failure"
                )

            return real_render(
                source,
                directory,
                number,
                deadline,
            )

        with patch.object(
            v,
            "render_page",
            side_effect=fail_second,
        ):

            self.denied(
                path,
                "pdf.synthetic_render_failure",
            )
