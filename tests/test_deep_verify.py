#!/usr/bin/env python3
"""Tests for tools/deep_verify.py. Run: python3 tests/test_deep_verify.py"""

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import deep_verify as dv  # noqa: E402


def node(order, number, title, role, words=300):
    return {"order": order, "number": number, "title": title, "role": role,
            "depth": number.count(".") + 1, "words": words, "wordsTotal": words}


STRUCTURE = {"nodes": [node(1, "1", "Alpha", "chapter"), node(2, "2", "Beta", "chapter"),
                       node(3, "3", "Gamma", "appendix")]}


def docx(parts):
    paras = []
    for text, heading in parts:
        style = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' if heading else ""
        paras.append("<w:p>%s<w:r><w:t>%s</w:t></w:r></w:p>" % (style, text))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", "<w:document>%s</w:document>" % "".join(paras))
    return out.getvalue()


class Notes(unittest.TestCase):
    def repo(self, parts):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "references").mkdir()
        (tmp / "references" / "notes.docx").write_bytes(docx(parts))
        return tmp

    def test_good_docx_passes_for_docx(self):
        repo = self.repo([("Alpha", True), ("some notes here", False),
                          ("Beta", True), ("more notes", False),
                          ("Gamma", True), ("appendix notes", False)])
        out = dv.check_notes(repo, STRUCTURE, 900)
        self.assertEqual(out["info"]["notes.docx"]["titlesMissing"], 0)
        self.assertEqual(out["info"]["notes.docx"]["emptyUnits"], 0)
        # epub and pdf are not there, so the section fails on those only
        self.assertEqual(sorted(p.split(" ")[0] for p in out["problems"]),
                         ["notes.epub", "notes.pdf"])

    def test_missing_empty_and_out_of_order(self):
        repo = self.repo([("Beta", True), ("x y", False), ("Alpha", True),
                          ("Gamma", True)])
        out = dv.check_notes(repo, STRUCTURE, 900)
        text = " ".join(out["problems"])
        self.assertIn("out of structure order", text)
        self.assertIn("no text under them (1, 3)", text)

    def test_missing_chapter(self):
        repo = self.repo([("Alpha", True), ("words", False)])
        out = dv.check_notes(repo, STRUCTURE, 900)
        self.assertTrue(any("2 of 3 chapters not found" in p for p in out["problems"]))


class Verified(unittest.TestCase):
    def test_both_ways(self):
        tmp = Path(tempfile.mkdtemp())
        path = tmp / "book-structure" / "user-reports"
        path.mkdir(parents=True)
        (path / "user-verified-structure.md").write_text(
            "verified: false\n\n- 1 Alpha\n- 2 Beta\n- 4 Delta\n- 5 Extra\n")
        out = dv.check_verified(tmp, STRUCTURE)
        self.assertEqual(out["verdict"], "FAIL")
        self.assertEqual(len(out["problems"]), 2)

    def test_missing_file_is_skipped(self):
        self.assertEqual(dv.check_verified(Path(tempfile.mkdtemp()), STRUCTURE)["verdict"],
                         "SKIPPED")


class Questions(unittest.TestCase):
    def test_no_file_fails(self):
        out = dv.check_questions(Path(tempfile.mkdtemp()), Path("."), STRUCTURE)
        self.assertEqual(out["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
