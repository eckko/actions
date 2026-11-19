#!/usr/bin/env python3
"""Tests for tools/notes_pdf.py. Run: python3 tests/test_notes_pdf.py"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import notes_pdf as np_  # noqa: E402

from pypdf import PdfReader, PdfWriter  # noqa: E402


def make_pdf(path, stamp=None):
    w = PdfWriter()
    w.add_blank_page(100, 100)
    if stamp:
        w.add_metadata({np_.KEY: stamp})
    with open(path, "wb") as f:
        w.write(f)


class NotesPdf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.refs = self.root / "references"
        self.refs.mkdir()
        self.report = self.root / "r.md"

    def tearDown(self):
        self.tmp.cleanup()

    def fake_convert(self, ok=True):
        def run(docx, out_dir):
            if not ok:
                return None, "LibreOffice could not convert notes.docx"
            out = Path(out_dir) / "notes.pdf"
            make_pdf(out)
            return out, ""
        return mock.patch.object(np_, "convert", run)

    def test_no_docx_nothing_to_do(self):
        make_pdf(self.refs / "notes.pdf", "sha256:x factor:2.5")
        self.assertFalse(np_.needed(self.root))

    def test_large_print_pdf_is_replaced_by_the_plain_one(self):
        (self.refs / "notes.docx").write_bytes(b"docx")
        make_pdf(self.refs / "notes.pdf", "sha256:x factor:2.5 flat nofoot")
        self.assertTrue(np_.needed(self.root))
        with self.fake_convert():
            self.assertEqual(np_.build(self.root, self.report), 0)
        self.assertEqual(np_.stamp_in(self.refs / "notes.pdf"), "")
        self.assertEqual((self.refs / "notes.docx").read_bytes(), b"docx")
        self.assertIn("replaced", self.report.read_text())
        self.assertFalse(np_.needed(self.root))          # second run: nothing to do

    def test_plain_pdf_is_left_alone(self):
        (self.refs / "notes.docx").write_bytes(b"docx")
        make_pdf(self.refs / "notes.pdf")
        before = (self.refs / "notes.pdf").read_bytes()
        self.assertFalse(np_.needed(self.root))
        with self.fake_convert():
            self.assertEqual(np_.build(self.root, self.report), 0)
        self.assertEqual((self.refs / "notes.pdf").read_bytes(), before)

    def test_missing_pdf_is_not_made_here(self):
        (self.refs / "notes.docx").write_bytes(b"docx")
        self.assertFalse(np_.needed(self.root))

    def test_failed_conversion_keeps_the_old_pdf(self):
        (self.refs / "notes.docx").write_bytes(b"docx")
        make_pdf(self.refs / "notes.pdf", "sha256:x factor:2.5")
        before = (self.refs / "notes.pdf").read_bytes()
        with self.fake_convert(ok=False):
            self.assertEqual(np_.build(self.root, self.report), 1)
        self.assertEqual((self.refs / "notes.pdf").read_bytes(), before)
        self.assertIn("NOT rebuilt", self.report.read_text())

    @unittest.skipUnless(shutil.which("soffice"), "LibreOffice not installed")
    def test_real_conversion_has_no_stamp(self):
        from docx import Document
        d = Document()
        d.add_heading("Chapter", 1)
        d.add_paragraph("Body text.")
        d.save(self.refs / "notes.docx")
        out, problem = np_.convert(self.refs / "notes.docx", self.root)
        self.assertEqual(problem, "")
        self.assertEqual(np_.stamp_in(out), "")
        self.assertEqual(len(PdfReader(str(out)).pages), 1)


if __name__ == "__main__":
    unittest.main()
