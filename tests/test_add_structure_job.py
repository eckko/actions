#!/usr/bin/env python3
"""Tests for tools/add_structure_job.py. Run: python3 tests/test_add_structure_job.py"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import add_structure_job as job  # noqa: E402


class PickEpub(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "references").mkdir()

    def touch(self, name):
        p = self.tmp / "references" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")

    def test_one_epub(self):
        self.touch("Book.epub")
        self.touch("Book.pdf")
        self.assertEqual(job.pick_epub(self.tmp).name, "Book.epub")

    def test_epub_in_a_subfolder(self):
        self.touch("books/Book.EPUB")
        self.assertEqual(job.pick_epub(self.tmp).name, "Book.EPUB")

    def test_none_fails(self):
        self.touch("Book.pdf")
        with self.assertRaises(SystemExit) as e:
            job.pick_epub(self.tmp)
        self.assertIn("No EPUB", str(e.exception))

    def test_several_fail(self):
        self.touch("a.epub")
        self.touch("b.epub")
        with self.assertRaises(SystemExit) as e:
            job.pick_epub(self.tmp)
        self.assertIn("More than one", str(e.exception))

    def test_our_own_notes_do_not_count(self):
        self.touch("book.epub")
        self.touch("book-notes-1-4.epub")
        self.touch("book-xray-notes-1-4.epub")
        self.assertEqual(job.pick_epub(self.tmp).name, "book.epub")

    def test_no_references_folder(self):
        shutil.rmtree(self.tmp / "references")
        with self.assertRaises(SystemExit):
            job.pick_epub(self.tmp)


class Branch(unittest.TestCase):
    def test_first(self):
        self.assertEqual(job.next_branch("2026-11-07", ""), "feat/2026-11-07/add-structure/v1")

    def test_highest_across_dates_plus_one(self):
        text = ("a\trefs/heads/feat/2026-11-05/add-structure/v2\n"
                "b\trefs/heads/feat/2026-11-06/add-structure/v10\n"
                "c\trefs/heads/feat/2026-11-06/add-questions/v99\n")
        self.assertEqual(job.next_branch("2026-11-07", text), "feat/2026-11-07/add-structure/v11")


class Note(unittest.TestCase):
    def test_report_says_nothing_was_verified_online(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        report = tmp / "r.md"
        report.write_text("# Verification report\n\n## Online verification\n\n_Not run yet._\n")
        job.online_note(report)
        text = report.read_text()
        self.assertNotIn("Not run yet", text)
        self.assertIn("no language model", text)
        job.online_note(report)
        self.assertEqual(report.read_text().count("no language model"), 1)


if __name__ == "__main__":
    unittest.main()
