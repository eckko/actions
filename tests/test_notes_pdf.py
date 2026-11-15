#!/usr/bin/env python3
"""Tests for tools/notes_pdf.py. Run: python3 tests/test_notes_pdf.py"""

import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import notes_pdf as np_  # noqa: E402

FAKE_OK = textwrap.dedent('''
    from pypdf import PdfWriter
    def build(source, out, factor):
        w = PdfWriter(); w.add_blank_page(100, 100)
        w.add_outline_item("Chapter", 0)
        with open(out, "wb") as f: w.write(f)
        return []
''')
FAKE_BAD = textwrap.dedent('''
    def build(source, out, factor):
        return ["PROBLEM: the PDF has no bookmarks"]
''')


class NotesPdf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.refs = self.root / "references"
        self.refs.mkdir()
        self.report = self.root / "r.md"
        self.ok = self.root / "ok.py"
        self.ok.write_text(FAKE_OK)
        self.bad = self.root / "bad.py"
        self.bad.write_text(FAKE_BAD)

    def tearDown(self):
        self.tmp.cleanup()

    def docx(self, data=b"docx one"):
        (self.refs / "notes.docx").write_bytes(data)

    def run_build(self, script):
        return np_.build(self.root, script, self.report)

    def test_no_docx_nothing_to_do(self):
        self.assertFalse(np_.needed(self.root))
        self.assertEqual(self.run_build(self.ok), 0)
        self.assertFalse((self.refs / "notes.pdf").exists())
        self.assertIn("no `notes.docx`", self.report.read_text())

    def test_builds_stamps_and_leaves_docx(self):
        self.docx()
        self.assertTrue(np_.needed(self.root))
        self.assertEqual(self.run_build(self.ok), 0)
        self.assertIn("added", self.report.read_text())
        self.assertEqual((self.refs / "notes.docx").read_bytes(), b"docx one")
        self.assertEqual(np_.stamp_in(self.refs / "notes.pdf"),
                         np_.stamp_of(self.refs / "notes.docx"))
        self.assertFalse(np_.needed(self.root))

    def test_second_run_changes_nothing(self):
        self.docx()
        self.run_build(self.ok)
        before = (self.refs / "notes.pdf").read_bytes()
        self.assertEqual(self.run_build(self.ok), 0)
        self.assertEqual((self.refs / "notes.pdf").read_bytes(), before)
        self.assertIn("already", self.report.read_text())

    def test_changed_docx_replaces_the_pdf(self):
        self.docx()
        self.run_build(self.ok)
        self.docx(b"docx two")
        self.assertTrue(np_.needed(self.root))
        self.run_build(self.ok)
        self.assertIn("replaced", self.report.read_text())
        self.assertFalse(np_.needed(self.root))

    def test_unstamped_pdf_is_replaced(self):
        self.docx()
        (self.refs / "notes.pdf").write_bytes(b"not a real pdf")
        self.assertTrue(np_.needed(self.root))

    def test_failed_build_keeps_the_old_pdf(self):
        self.docx()
        (self.refs / "notes.pdf").write_bytes(b"old")
        self.assertEqual(self.run_build(self.bad), 1)
        self.assertEqual((self.refs / "notes.pdf").read_bytes(), b"old")
        self.assertIn("NOT rebuilt", self.report.read_text())


if __name__ == "__main__":
    unittest.main()
