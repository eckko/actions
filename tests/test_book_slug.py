#!/usr/bin/env python3
"""Tests for tools/book_slug.py. Run: python3 tests/test_book_slug.py

The same cases are in eckko/library tests/slug.test.mjs: keep them equal.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import book_slug  # noqa: E402

CASES = [
    ("Deep Work", "deep-work"),
    ("Thinking, Fast and Slow", "thinking-fast-and-slow"),
    ("Deep_Work", "deep-work"),
    ("  Make   It  Stick  ", "make-it-stick"),
    ("Don't Panic!", "dont-panic"),
    ("Rock-n-Roll", "rock-n-roll"),
    ("Think - Fast", "think-fast"),
    ("Café Society", "cafe-society"),
    ("C++ in Depth (2nd ed.)", "c-in-depth-2nd-ed"),
    ("Mind/Body", "mindbody"),
    ("---", ""),
    ("अर्थशास्त्र", ""),
    ("", ""),
]


class BookSlug(unittest.TestCase):
    def test_cases(self):
        for title, want in CASES:
            with self.subTest(title=title):
                self.assertEqual(book_slug.slug(title), want)

    def test_empty_title_stops(self):
        with self.assertRaises(SystemExit):
            book_slug.main(["!!!"])

    def test_too_long_stops(self):
        with self.assertRaises(SystemExit):
            book_slug.main(["a" * 101])


if __name__ == "__main__":
    unittest.main()
