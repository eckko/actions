#!/usr/bin/env python3
"""Tests for tools/subject_versions.py. Run: python3 tests/test_subject_versions.py"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import subject_versions as sv  # noqa: E402

TAGS = ["3.1.12", "3.2.5", "3.10.0", "2.9.9", "v4.0.0", "latest", "3.2"]


class VersionTest(unittest.TestCase):
    def test_normalise(self):
        self.assertEqual(sv.normalise("3.1.12", True), "3.1.12")
        self.assertEqual(sv.normalise("3.1.12", False), "3")
        self.assertEqual(sv.normalise("v3", False), "3")
        self.assertEqual(sv.normalise(" 2 ", True), "2")
        for bad in ("", "x", "3.", "1.2.3.4", "3.x"):
            with self.assertRaises(SystemExit):
                sv.normalise(bad, True)

    def test_resolve_major_picks_newest_numerically(self):
        self.assertEqual(sv.resolve("3", TAGS), "3.10.0")
        self.assertEqual(sv.resolve("3.2", TAGS), "3.2.5")
        self.assertEqual(sv.resolve("4", TAGS), "4.0.0")

    def test_resolve_exact(self):
        self.assertEqual(sv.resolve("3.1.12", TAGS), "3.1.12")
        with self.assertRaises(SystemExit):
            sv.resolve("3.1.13", TAGS)
        with self.assertRaises(SystemExit):
            sv.resolve("9", TAGS)

class ItemrcFor(unittest.TestCase):
    def test_a_matching_major_is_kept(self):
        self.assertEqual(sv.itemrc_for("3", "3.4.0"), "")
        self.assertEqual(sv.itemrc_for("v3", "3.4.0"), "")

    def test_another_major_becomes_the_tag(self):
        self.assertEqual(sv.itemrc_for("2", "3.4.0"), "3.4.0")
        self.assertEqual(sv.itemrc_for("2.9.0", "3.4.0"), "3.4.0")

    def test_the_command_prints_the_value(self):
        # Plain media reads this command's output; it once printed nothing.
        tool = str(Path(sv.__file__))
        for args, want in ((("3", "1.0.0"), "1.0.0"), (("3", "3.4.0"), "")):
            out = subprocess.run([sys.executable, tool, "itemrc", *args],
                                 capture_output=True, text=True, check=True)
            self.assertEqual(out.stdout.strip(), want)

    def test_exact_pins(self):
        self.assertEqual(sv.itemrc_for("3.4.0", "3.4.0"), "")
        self.assertEqual(sv.itemrc_for("3.5.1", "3.4.0"), "")
        self.assertEqual(sv.itemrc_for("3.3.9", "3.4.0"), "3.4.0")
        self.assertEqual(sv.itemrc_for("3.4.0", "3.4.2"), "3.4.2")

    def test_minor_pins(self):
        self.assertEqual(sv.itemrc_for("3.4", "3.4.2"), "")
        self.assertEqual(sv.itemrc_for("3.5", "3.4.2"), "")
        self.assertEqual(sv.itemrc_for("3.3", "3.4.2"), "3.4.2")

    def test_the_tag_must_be_exact(self):
        with self.assertRaises(SystemExit):
            sv.itemrc_for("3", "3")


if __name__ == "__main__":
    unittest.main()
