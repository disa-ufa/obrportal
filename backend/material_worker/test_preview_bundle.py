from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from PIL import Image
from reportlab.pdfgen import canvas

import pdf_validation as pdf
import preview_bundle as p


class PreviewBundleTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(
            prefix="mat4c1-",
            dir="/tmp",
        )

        self.addCleanup(self.temp.cleanup)

        base = Path(self.temp.name).resolve()

        self.root = base / "store"
        self.job = base / "job"

        self.root.mkdir(mode=0o700)
        self.job.mkdir(mode=0o700)

        self.scope = p.Scope(
            competition_id=str(uuid4()),
            application_id=str(uuid4()),
            material_id=str(uuid4()),
            version_id=str(uuid4()),
            slot="application_form",
            source_sha256="a" * 64,
        )

        self.inputs = (
            self.make_page(1, "blue"),
            self.make_page(2, "green"),
        )

    def make_page(self, number, color):
        path = self.job / (
            str(uuid4()) + ".png"
        )

        with Image.new(
            "RGB", (120, 80), color
        ) as image:
            image.save(path, format="PNG")

        return path, p.Page(
            number=number,
            width=120,
            height=80,
            size_bytes=path.stat().st_size,
            sha256=pdf.digest(path),
        )

    def publish(self, scope=None, inputs=None):
        return p.publish_bundle(
            root=self.root,
            job_root=self.job,
            scope=scope or self.scope,
            inputs=self.inputs if inputs is None else inputs,
        )

    def verify(self, result, scope=None):
        return p.verify_bundle(
            root=self.root,
            scope=scope or self.scope,
            expected_manifest_sha256=result.manifest_sha256,
        )

    def stored_dir(self):
        return self.root / self.scope.version_id

    def test_complete_bundle(self):
        result = self.publish()

        self.assertEqual(result.page_count, 2)
        self.assertEqual(self.verify(result), result)

        for path, page in self.inputs:
            stored = self.stored_dir() / p.page_name(page.number)

            self.assertEqual(
                stored.read_bytes(), path.read_bytes()
            )

    def test_idempotent_replay(self):
        result = self.publish()

        manifest = self.stored_dir() / "manifest.json"
        identity = manifest.stat().st_ino

        self.assertEqual(self.publish(), result)
        self.assertEqual(manifest.stat().st_ino, identity)

    def test_replacement_preserves_old_bundle(self):
        first = self.publish()

        new_scope = replace(
            self.scope,
            version_id=str(uuid4()),
            source_sha256="b" * 64,
        )

        second = self.publish(
            scope=new_scope,
            inputs=(self.make_page(1, "red"),),
        )

        self.assertNotEqual(
            first.manifest_sha256,
            second.manifest_sha256,
        )

        self.assertEqual(self.verify(first), first)

        self.assertEqual(
            self.verify(second, new_scope),
            second,
        )

    def test_same_version_different_content_denied(self):
        first = self.publish()

        with self.assertRaises(p.PreviewError):
            self.publish(
                inputs=(self.make_page(1, "red"),)
            )

        self.assertEqual(self.verify(first), first)

    def test_foreign_application_denied(self):
        result = self.publish()

        foreign = replace(
            self.scope,
            application_id=str(uuid4()),
        )

        with self.assertRaisesRegex(
            p.PreviewError, "preview.scope_mismatch"
        ):
            self.verify(result, foreign)

    def test_corrupted_page_denied(self):
        result = self.publish()

        page = self.stored_dir() / "page-001.png"

        data = bytearray(page.read_bytes())
        data[-1] ^= 1
        page.write_bytes(data)

        with self.assertRaisesRegex(
            p.PreviewError, "preview.page_hash_mismatch"
        ):
            self.verify(result)

    def test_incomplete_bundle_denied(self):
        self.stored_dir().mkdir(mode=0o700)

        with self.assertRaisesRegex(
            p.PreviewError, "preview.bundle_incomplete"
        ):
            self.publish()

        self.assertTrue(self.stored_dir().is_dir())

    def test_partial_write_cleanup(self):
        path, page = self.inputs[1]

        bad = replace(page, sha256="0" * 64)

        with self.assertRaisesRegex(
            p.PreviewError, "preview.page_hash_mismatch"
        ):
            self.publish(
                inputs=(self.inputs[0], (path, bad))
            )

        self.assertFalse(self.stored_dir().exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_original_identity_mismatch_denied(self):
        result = self.publish()

        wrong = replace(
            self.scope,
            source_sha256="0" * 64,
        )

        with self.assertRaisesRegex(
            p.PreviewError, "preview.scope_mismatch"
        ):
            self.verify(result, wrong)

    def test_symlink_input_denied(self):
        path, page = self.inputs[0]

        link = self.job / "link.png"
        link.symlink_to(path)

        with self.assertRaisesRegex(
            p.PreviewError, "preview.invalid_job_path"
        ):
            self.publish(inputs=((link, page),))

        self.assertFalse(self.stored_dir().exists())

    def test_presentation_page_limit(self):
        scope = replace(
            self.scope, slot="presentation"
        )

        inputs = tuple(
            self.make_page(i, "blue")
            for i in range(1, 9)
        )

        with self.assertRaisesRegex(
            p.PreviewError, "preview.page_count_invalid"
        ):
            self.publish(scope=scope, inputs=inputs)

    def test_page_sequence_denied(self):
        with self.assertRaisesRegex(
            p.PreviewError, "preview.page_sequence_invalid"
        ):
            self.publish(inputs=(self.inputs[1],))

    def test_wrong_png_dimensions_denied(self):
        path, page = self.inputs[0]

        wrong = replace(page, width=121)

        with self.assertRaisesRegex(
            p.PreviewError, "preview.png_dimensions_mismatch"
        ):
            self.publish(inputs=((path, wrong),))

    def test_manifest_tampering_denied(self):
        result = self.publish()

        manifest = self.stored_dir() / "manifest.json"

        with manifest.open("ab") as stream:
            stream.write(b" ")

        with self.assertRaisesRegex(
            p.PreviewError, "preview.manifest_hash_mismatch"
        ):
            self.verify(result)

    def test_missing_page_denied(self):
        result = self.publish()

        (
            self.stored_dir() / "page-002.png"
        ).unlink()

        with self.assertRaisesRegex(
            p.PreviewError, "preview.bundle_inventory_mismatch"
        ):
            self.verify(result)

    def test_real_pdf_pipeline(self):

        source = self.job / "synthetic.pdf"

        document = canvas.Canvas(
            str(source), pagesize=(595, 842)
        )

        for number in (1, 2):
            document.drawString(
                40, 780, "Synthetic page %d" % number
            )
            document.showPage()

        document.save()

        original = pdf.digest(source)

        scope = replace(
            self.scope,
            source_sha256=original,
        )

        with pdf.validate_pdf(
            slot=scope.slot,
            source=source,
            work_root=self.job,
            expected_sha256=original,
        ) as validated:

            inputs = tuple(
                (
                    page.path,
                    p.Page(
                        number=page.number,
                        width=page.width,
                        height=page.height,
                        size_bytes=page.size_bytes,
                        sha256=page.sha256,
                    ),
                )
                for page in validated.pages
            )

            result = self.publish(
                scope=scope,
                inputs=inputs,
            )

            temporary_pages = [
                page.path for page in validated.pages
            ]

        for path in temporary_pages:
            self.assertFalse(path.exists())

        self.assertEqual(
            self.verify(result, scope),
            result,
        )

        self.assertEqual(
            pdf.digest(source), original
        )

        for number in (1, 2):

            path = (
                self.root / scope.version_id /
                p.page_name(number)
            )

            with Image.open(path) as image:
                image.load()
                self.assertEqual(image.format, "PNG")
