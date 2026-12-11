from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

import olefile
from PIL import Image

import pdf_validation as pdf
import word_validation as v


class WordValidationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.fixtures = tempfile.TemporaryDirectory(
            prefix="word-fixtures-",
            dir="/tmp",
        )

        cls.addClassCleanup(cls.fixtures.cleanup)

        cls.fixture_root = Path(
            cls.fixtures.name
        ).resolve()

        source = cls.fixture_root / "lesson.rtf"

        source.write_bytes(
            b"{\\rtf1\\ansi\\deff0 "
            b"{\\fonttbl{\\f0 Arial;}}"
            b"\\f0\\fs28 "
            b"OBRPORTAL SYNTHETIC LESSON"
            b"\\par Lesson plan."
            b"\\par Test document.}"
        )

        for ext, target in (
            ("docx", "docx:Office Open XML Text"),
            ("doc", "doc:MS Word 97"),
        ):

            output = cls.fixture_root / ext
            output.mkdir(mode=0o700)

            profile = (
                cls.fixture_root /
                ("profile-" + ext)
            )

            subprocess.run(
                [
                    "libreoffice",
                    "-env:UserInstallation=" +
                        profile.as_uri(),
                    "--headless",
                    "--nologo",
                    "--norestore",
                    "--convert-to",
                    target,
                    "--outdir",
                    str(output),
                    str(source),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
                timeout=60,
            )

            result = output / ("lesson." + ext)

            if not result.is_file():
                raise RuntimeError(
                    "WORD_FIXTURE_NOT_CREATED"
                )

            setattr(cls, ext, result)

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="word-test-",
            dir="/tmp",
        )

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name).resolve()

        self.work = self.root / "work"
        self.work.mkdir(mode=0o700)

    def tearDown(self):

        self.assertEqual(list(self.work.iterdir()), [])

    def validate(
        self,
        source,
        extension=".docx",
        **changes,
    ):

        args = {
            "slot": "lesson_plan",
            "source": source,
            "extension": extension,
            "work_root": self.work,
            "expected_sha256": pdf.digest(source),
        }

        args.update(changes)

        return v.validate_word(**args)

    def denied(
        self,
        source,
        code,
        extension=".docx",
        **changes,
    ):

        original = pdf.digest(source)

        with self.assertRaisesRegex(
            v.WordValidationError,
            code,
        ):

            with self.validate(
                source,
                extension,
                **changes,
            ):
                self.fail("Forbidden Word accepted")

        self.assertEqual(
            pdf.digest(source),
            original,
        )

        self.assertEqual(
            list(self.work.iterdir()), []
        )

    def modified_zip(
        self,
        replacements=None,
        extra=None,
    ):

        replacements = replacements or {}
        extra = extra or []

        result = self.root / "modified.docx"

        with zipfile.ZipFile(self.docx) as original:

            with zipfile.ZipFile(
                result,
                "w",
                compression=zipfile.ZIP_DEFLATED,
            ) as output:

                for info in original.infolist():

                    data = replacements.get(
                        info.filename
                    )

                    if data is None:
                        data = original.read(info)

                    output.writestr(
                        info.filename, data
                    )

                with warnings.catch_warnings():

                    warnings.simplefilter(
                        "ignore", UserWarning
                    )

                    for name, data in extra:

                        output.writestr(name, data)

        return result

    def check_valid(self, source, extension):

        checksum = pdf.digest(source)

        with self.validate(
            source,
            extension,
        ) as result:

            self.assertEqual(
                result.source_sha256,
                checksum,
            )

            self.assertEqual(
                result.detected_content_type,
                v.MIME_TYPES[extension],
            )

            self.assertEqual(
                result.page_count, 1
            )

            self.assertEqual(
                len(result.pages), 1
            )

            page = result.pages[0]

            self.assertEqual(
                pdf.digest(page.path),
                page.sha256,
            )

            with Image.open(page.path) as image:

                image.load()

                self.assertEqual(
                    image.format, "PNG"
                )

                self.assertLessEqual(
                    max(image.size), 1600
                )

            preview_path = page.path

        self.assertFalse(preview_path.exists())

        self.assertEqual(
            pdf.digest(source),
            checksum,
        )

    def test_real_docx_and_preview(self):

        self.check_valid(self.docx, ".docx")

    def test_real_legacy_doc_and_preview(self):

        self.check_valid(self.doc, ".doc")

    def test_fake_word_denied(self):

        source = self.root / "fake.docx"

        source.write_bytes(b"Not a Word document")

        self.denied(
            source,
            "word.format_mismatch",
        )

    def test_wrong_extension_denied(self):

        self.denied(
            self.doc,
            "word.format_mismatch",
            extension=".docx",
        )

    def test_archive_path_traversal_denied(self):

        source = self.modified_zip(
            extra=[
                ("../outside.txt", b"fixture")
            ]
        )

        self.denied(
            source,
            "word.unsafe_archive_path",
        )

    def test_duplicate_archive_entry_denied(self):

        source = self.modified_zip(
            extra=[
                ("word/document.xml", b"duplicate")
            ]
        )

        self.denied(
            source,
            "word.duplicate_archive_entry",
        )

    def test_macro_part_denied(self):

        source = self.modified_zip(
            extra=[
                ("word/vbaProject.bin", b"test marker")
            ]
        )

        self.denied(
            source,
            "word.active_or_embedded_content",
        )

    def test_external_relationship_denied(self):

        relationship = (
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rIdSynthetic" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            b'TargetMode="External" Target="https://example.org/image.png"/>'
            b'</Relationships>'
        )

        source = self.modified_zip(
            extra=[
                (
                    "word/_rels/synthetic.xml.rels",
                    relationship,
                )
            ]
        )

        self.denied(
            source,
            "word.external_relationship_denied",
        )

    def test_dtd_and_entities_denied(self):

        source = self.modified_zip(
            extra=[
                (
                    "word/synthetic.xml",
                    b'<!DOCTYPE test [<!ENTITY x "test">]><test>&x;</test>',
                )
            ]
        )

        self.denied(
            source,
            "word.unsafe_or_invalid_xml",
        )

    def test_encrypted_legacy_doc_flag_denied(self):

        source = self.root / "encrypted.doc"

        shutil.copyfile(self.doc, source)

        with olefile.OleFileIO(
            str(source),
            write_mode=True,
        ) as compound:

            with compound.openstream(
                "WordDocument"
            ) as stream:

                data = bytearray(stream.read())

            flags = struct.unpack_from(
                "<H", data, 10
            )[0]

            struct.pack_into(
                "<H", data, 10,
                flags | 0x0100,
            )

            compound.write_stream(
                "WordDocument",
                bytes(data),
            )

        self.denied(
            source,
            "word.encrypted_not_allowed",
            extension=".doc",
        )

    def test_expanded_archive_limit(self):

        with patch.object(
            v, "MAX_ARCHIVE_BYTES", 100
        ):

            self.denied(
                self.docx,
                "word.expanded_size_exceeded",
            )

    def test_wrong_hash_denied(self):

        self.denied(
            self.docx,
            "word.source_hash_mismatch",
            expected_sha256="0" * 64,
        )

    def test_failed_conversion_cleanup(self):

        def fail(source, directory, extension):

            (
                directory / "partial.pdf"
            ).write_bytes(b"partial output")

            raise v.WordValidationError(
                "word.synthetic_conversion_failure"
            )

        with patch.object(
            v, "convert_to_pdf",
            side_effect=fail,
        ):

            self.denied(
                self.docx,
                "word.synthetic_conversion_failure",
            )

    def test_ordinary_https_relationship_allowed(self):

        relationship = (
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rIdSynthetic" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
            b'TargetMode="External" Target="https://example.org/"/>'
            b'</Relationships>'
        )

        v.inspect_xml(
            "word/_rels/synthetic.xml.rels",
            relationship,
        )
