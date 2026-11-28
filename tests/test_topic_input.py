#!/usr/bin/env python3
"""Tests for tools/topic_input.py. Run: python3 tests/test_topic_input.py"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import topic_input as ti  # noqa: E402


class Parse(unittest.TestCase):
    def test_one_topic(self):
        self.assertEqual(ti.parse(" Social "), ["social"])

    def test_several_topics_space_or_comma(self):
        self.assertEqual(ti.parse("habit, social  writing"), ["habit", "social", "writing"])

    def test_duplicates_hash_and_owner_prefix(self):
        self.assertEqual(ti.parse("#habit eckko/habit Habit", owner="eckko"), ["habit"])

    def test_all_stands_alone(self):
        self.assertEqual(ti.parse("All"), ["all"])
        self.assertEqual(ti.parse("habit, all social"), ["all"])

    def test_empty_is_rejected(self):
        for raw in ("", "   ", ",", None):
            with self.assertRaises(ValueError):
                ti.parse(raw)

    def test_placeholder_and_bad_names_are_rejected(self):
        for raw in ("choose", "bad_name", "-x", "a" * 51):
            with self.assertRaises(ValueError):
                ti.parse(raw)


if __name__ == "__main__":
    unittest.main()
