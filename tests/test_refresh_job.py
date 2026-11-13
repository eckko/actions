#!/usr/bin/env python3
"""Tests for tools/refresh_job.py. Run: python3 tests/test_refresh_job.py"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import refresh_job  # noqa: E402


class RefreshJob(unittest.TestCase):
    """What the workflow decides before it builds a book."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def touch(self, name, text="x"):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_book_and_notes_epub(self):
        self.touch("references/Book.epub")
        self.touch("references/Book-Notes.epub")
        self.touch("references/Book.pdf")
        self.assertEqual(refresh_job.pick_files(self.tmp),
                         ("references/Book.epub",
                          "references/Book-Notes.epub", True))

    def test_an_epub_alone_is_buildable(self):
        # no notes, no questions.json, no book-structure/: still built
        self.touch("references/Book.epub")
        self.assertEqual(refresh_job.pick_files(self.tmp),
                         ("references/Book.epub", "", True))

    def test_an_epub_with_notes_and_no_questions_is_buildable(self):
        self.touch("references/Book.epub")
        self.touch("references/notes.epub")
        self.assertEqual(refresh_job.pick_files(self.tmp),
                         ("references/Book.epub", "references/notes.epub",
                          True))

    def test_originals_folder_is_skipped(self):
        self.touch("references/Book_reader.epub")
        self.touch("references/originals/Book.epub")
        self.touch("references/Book-Notes_reader.epub")
        self.touch("references/notes/originals/Book-Notes.epub")
        self.assertEqual(refresh_job.pick_files(self.tmp),
                         ("references/Book_reader.epub",
                          "references/Book-Notes_reader.epub", True))

    def test_two_book_epubs_stop(self):
        self.touch("references/a.epub")
        self.touch("references/b.epub")
        with self.assertRaises(SystemExit):
            refresh_job.pick_files(self.tmp)

    def test_quiz_only_needs_questions(self):
        self.touch("questions.json", json.dumps({"questions": []}))
        self.assertFalse(refresh_job.pick_files(self.tmp)[2])
        self.touch("questions.json", json.dumps({"id": "a-book",
                                                 "questions": []}))
        self.assertTrue(refresh_job.pick_files(self.tmp)[2])
        self.touch("questions.json", json.dumps({"questions": [{"id": 1}]}))
        self.assertEqual(refresh_job.pick_files(self.tmp), ("", "", True))

    def test_unreadable_questions_stop(self):
        self.touch("questions.json", "{nope")
        with self.assertRaises(SystemExit):
            refresh_job.pick_files(self.tmp)

    def test_no_files_is_not_buildable(self):
        self.assertEqual(refresh_job.pick_files(self.tmp), ("", "", False))

    def test_tags_drop_book(self):
        self.assertEqual(
            refresh_job.subject_tags(["book", "habit", "", "favourite"]),
            ["habit", "favourite"])

    def test_parse_books(self):
        self.assertEqual(refresh_job.parse_books("a, b\nc a"),
                         ["a", "b", "c"])
        self.assertEqual(refresh_job.parse_books(" Changed "), ["changed"])
        self.assertEqual(refresh_job.parse_books("ALL"), ["all"])

    def test_parse_books_rejects(self):
        for bad in ("", "  ", "a/b", "x;rm", "$(id)"):
            with self.assertRaises(SystemExit):
                refresh_job.parse_books(bad)


if __name__ == "__main__":
    unittest.main()
