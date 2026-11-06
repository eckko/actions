#!/usr/bin/env python3
"""Tests for tools/book_status.py. Run: python3 tests/test_book_status.py"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import book_status as bs  # noqa: E402


def tree(*entries):
    return "\n".join("100644 blob %s\t%s" % (blob, path)
                     for path, blob in entries)


FULL = tree(
    ("references/book.epub", "a" * 40),
    ("references/book.pdf", "b" * 40),
    ("references/notes.epub", "c" * 40),
    ("references/notes.pdf", "d" * 40),
    ("references/notes.docx", "e" * 40),
    ("book-structure/chapters.json", "f" * 40),
    ("questions.json", "9" * 40),
)
QUIZ = json.dumps({"id": "real", "concepts": [
    {"unit": "Chapter 1"}, {"unit": "Chapter 1"}, {"unit": "Chapter 2"}]})


class CollectTest(unittest.TestCase):
    def test_complete_book(self):
        got = bs.collect(FULL, QUIZ)
        self.assertTrue(got["files"]["formats"]["epub"]["present"])
        self.assertFalse(got["files"]["formats"]["docx"]["present"])
        self.assertEqual(got["notes"]["formats"]["docx"]["hash"], "e" * 12)
        self.assertEqual(got["quiz"], {"present": True, "hash": "9" * 12,
                                       "units": 2})
        self.assertEqual(got["reasons"], [])     # the book docx is optional

    def test_no_questions_file_needs_no_text(self):
        self.assertFalse(bs.collect(tree(("references/book.epub", "a" * 40)))["quiz"]["present"])

    def test_notes_are_not_mistaken_for_the_book(self):
        got = bs.collect(tree(("references/notes.epub", "c" * 40)))
        self.assertFalse(got["files"]["formats"]["epub"]["present"])
        self.assertTrue(got["notes"]["formats"]["epub"]["present"])

    def test_missing_files_give_reasons(self):
        got = bs.collect(tree(("references/book.epub", "a" * 40)))
        codes = {(r["stage"], r.get("format")) for r in got["reasons"]}
        self.assertIn(("files", "pdf"), codes)
        self.assertIn(("notes", "docx"), codes)
        self.assertIn(("structure", None), codes)
        self.assertIn(("quiz", None), codes)

    def test_quiz_that_cannot_be_read_is_an_error_not_a_guess(self):
        with self.assertRaises(ValueError):
            bs.collect(FULL, None)
        with self.assertRaises(ValueError):
            bs.collect(FULL, "not json")

    def test_comic_toolbox_style_empty_quiz_is_no_quiz(self):
        empty = json.dumps({"id": "the-comic-toolbox", "book": "The Comic Toolbox",
                            "concepts": [], "questions": []})
        got = bs.collect(FULL, empty)
        self.assertFalse(got["quiz"]["present"])
        self.assertIn({"code": "missing_file", "stage": "quiz"}, got["reasons"])
        placeholder = json.dumps({"id": "x", "book": "Sample Book",
                                  "concepts": [{"unit": "Lesson 1"}]})
        self.assertFalse(bs.collect(FULL, placeholder)["quiz"]["present"])

    def test_sample_or_empty_quiz_is_not_built(self):
        sample = json.dumps({"id": "sample-book", "concepts": [{"unit": "x"}]})
        self.assertFalse(bs.collect(FULL, sample)["quiz"]["present"])
        empty = json.dumps({"id": "real", "concepts": []})
        self.assertFalse(bs.collect(FULL, empty)["quiz"]["present"])

    def test_hash_changes_when_a_file_changes(self):
        other = FULL.replace("a" * 40, "1" * 40)
        self.assertNotEqual(
            bs.collect(FULL, QUIZ)["files"]["formats"]["epub"]["hash"],
            bs.collect(other, QUIZ)["files"]["formats"]["epub"]["hash"])
        moved = FULL.replace("f" * 40, "2" * 40)
        self.assertNotEqual(bs.collect(FULL, QUIZ)["structure"]["hash"],
                            bs.collect(moved, QUIZ)["structure"]["hash"])


if __name__ == "__main__":
    unittest.main()
