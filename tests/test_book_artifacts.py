#!/usr/bin/env python3
"""Tests for tools/book_artifacts.py. Run: python3 tests/test_book_artifacts.py"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import book_artifacts as ba  # noqa: E402


def node(number, title, role, depth=None, words=500):
    return {"number": number, "title": title, "role": role,
            "depth": depth or number.count(".") + 1, "wordsTotal": words}


NODES = [node("1", "Title Page", "front", words=0),
         node("2", "Part One", "part"),
         node("2.1", "Alpha Chapter", "chapter"),
         node("2.1.1", "Sub A", "section"),
         node("2.2", "Beta Chapter", "chapter"),
         node("3", "Appendix X", "appendix"),
         node("4", "Index", "back", words=10)]
TOC = "# Verified\n\nNodes\n" + "\n".join(
    "- %s %s" % (n["number"], n["title"]) for n in NODES) + "\n"


def docx(*words):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>%s</w:t></w:p>" % " </w:t></w:p><w:p><w:t>".join(words))
    return out.getvalue()


def epub(*words):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("OEBPS/c1.xhtml", "<html><body><h1>%s</h1></body></html>" % "</h1><h1>".join(words))
        z.writestr("OEBPS/style.css", "Alpha Chapter")
    return out.getvalue()


def pdf(*titles):
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    for title in titles:
        writer.add_outline_item(title, 0)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class Book:
    """A throwaway git repo: write files, commit on a given day, tag."""

    def __init__(self, root):
        self.dir = Path(root)
        self.git("init", "-q", "-b", "main")

    def git(self, *args, day="2026-01-01"):
        env = {"GIT_AUTHOR_DATE": day + "T12:00:00", "GIT_COMMITTER_DATE": day + "T12:00:00",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
               "PATH": "/usr/bin:/bin:/usr/local/bin"}
        subprocess.run(["git", "-C", str(self.dir), "-c", "user.name=t", "-c", "user.email=t@t",
                        *args], check=True, capture_output=True, env=env)

    def put(self, path, data, day="2026-01-01"):
        target = self.dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode())
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "add " + path, day=day)

    def rows(self):
        return {r["k"]: r for r in ba.build(ba.GitRepo(self.dir))}


def structure_json():
    return json.dumps({"nodes": NODES})


def bank(**extra):
    out = {"questions": [{"id": "q1", "node": "2.1", "q": "x"},
                         {"id": "q2", "unitTitle": "Beta Chapter", "q": "y"}]}
    out.update(extra)
    return json.dumps(out)


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.book = Book(self._tmp.name)

    def full(self):
        b = self.book
        b.put("images/cover.PNG", b"x", "2026-02-01")
        b.put("references/book.epub", b"x", "2026-02-02")
        b.put("references/book.pdf", b"x", "2026-02-03")
        b.put(ba.STRUCTURE, structure_json(), "2026-03-01")
        b.put(ba.VERIFIED, TOC, "2026-03-05")
        b.put("references/notes.docx", docx("Part One", "Alpha Chapter", "Beta Chapter", "Appendix X"),
              "2026-03-02")
        b.put("references/notes.epub", epub("Part One", "Alpha Chapter", "Beta Chapter", "Appendix X"),
              "2026-03-03")
        b.put("references/notes.pdf", pdf("Part One", "Alpha Chapter", "Beta Chapter", "Appendix X"),
              "2026-03-04")
        b.put("questions.json", bank(), "2026-03-06")
        b.git("tag", "-a", "v1.2.0", "-m", "v", day="2026-03-07")
        return b.rows()


class EmptyBook(Case):
    def test_nothing_added(self):
        self.book.put("README.md", "x")
        rows = self.book.rows()
        self.assertEqual(list(rows), list(ba.ARTIFACTS))
        self.assertEqual({k: r["s"] for k, r in rows.items()}, {
            "cover": "bad", "book.epub": "bad", "book.pdf": "bad",
            "user-verified-structure.md": "na", "TOC": "bad", "notes.pdf": "bad",
            "notes.epub": "bad", "notes.docx": "bad", "questions": "bad", "latest tag": "na",
            "latest commit": "ok"})
        self.assertEqual(rows["user-verified-structure.md"]["c"], "file missing")


class Everything(Case):
    def test_all_green(self):
        rows = self.full()
        self.assertEqual({k: r["s"] for k, r in rows.items()}, {k: "ok" for k in ba.ARTIFACTS})
        self.assertEqual(rows["cover"]["c"], "images/cover.PNG")        # any letter case
        self.assertEqual(rows["cover"]["at"], "2026-02-01")
        self.assertEqual(rows["book.pdf"]["at"], "2026-02-03")
        self.assertEqual(rows["user-verified-structure.md"]["c"], "9 lines, 7 TOC nodes")
        self.assertEqual(rows["TOC"]["at"], "2026-03-05")               # later of the two files
        self.assertEqual(rows["notes.docx"]["at"], "2026-03-05")
        self.assertEqual(rows["notes.docx"]["c"], "all 4 chapters found")  # part, 2 chapters, appendix
        self.assertEqual(rows["questions"]["c"], "all 2 chapters covered; 2 questions in total")
        self.assertEqual(rows["latest tag"]["v"], "v1.2.0")
        self.assertEqual(rows["latest tag"]["at"], "2026-03-07")
        self.assertEqual(rows["latest commit"]["s"], "ok")
        self.assertEqual(rows["latest commit"]["at"], "2026-03-06")
        self.assertEqual(rows["latest commit"]["c"], "add questions.json")
        self.assertRegex(rows["latest commit"]["v"], r"^[0-9a-f]{7,}$")


class Verified(Case):
    def verified(self, text):
        if not (self.book.dir / "questions.json").exists():
            self.full()
        self.book.put(ba.VERIFIED, text, "2026-04-01")
        return self.book.rows()

    def test_empty_short_and_unreadable(self):
        rows = self.verified("")
        self.assertEqual(rows["user-verified-structure.md"]["s"], "na")
        self.assertIn("empty file, 0 lines", rows["user-verified-structure.md"]["c"])
        for key in ("TOC", "notes.pdf", "notes.epub", "notes.docx", "questions"):
            self.assertEqual(rows[key]["s"], "na", key)
        rows = self.verified("- 1 A\n- 2 B\n- 3 C\n- 4 D\n")
        self.assertEqual(rows["user-verified-structure.md"]["c"], "4 lines (needs 5 or more)")
        self.assertEqual(rows["user-verified-structure.md"]["s"], "na")
        rows = self.verified("one\ntwo\nthree\nfour\nfive\n")
        self.assertEqual(rows["user-verified-structure.md"]["s"], "bad")
        self.assertEqual(rows["TOC"]["s"], "na")

    def test_toc_differs_both_ways(self):
        rows = self.verified(TOC.replace("- 2.2 Beta Chapter", "- 2.9 Gamma").replace(
            "- 4 Index", "- 4 Index\n- 5 Glossary"))
        self.assertEqual(rows["TOC"]["s"], "bad")
        self.assertIn("not in structure.json: 2.9, 5", rows["TOC"]["c"])
        self.assertIn("not in your TOC: 2.2", rows["TOC"]["c"])
        self.assertNotIn("Gamma", rows["TOC"]["c"])                    # numbers only, no titles

    def test_na_rows_keep_counts_and_dates(self):
        rows = self.verified("")
        self.assertEqual(rows["TOC"]["c"], "nothing to compare; 4 top-level entries, 7 nodes")
        self.assertIn("2 questions in total", rows["questions"]["c"])


class Notes(Case):
    def test_missing_headings_in_each_format(self):
        self.full()
        for name, data in (("docx", docx("Part One", "Alpha Chapter")),
                           ("epub", epub("Part One", "Alpha Chapter")),
                           ("pdf", pdf("Part One", "Alpha Chapter"))):
            self.book.put("references/notes." + name, data, "2026-05-01")
        rows = self.book.rows()
        for name in ("docx", "epub", "pdf"):
            row = rows["notes." + name]
            self.assertEqual(row["s"], "bad", name)
            self.assertEqual(row["c"], "2 of 4 chapters missing: 2.2, 3", name)
            self.assertEqual(row["at"], "2026-05-01")

    def test_unreadable_file_and_style_files_do_not_count(self):
        self.full()
        self.book.put("references/notes.docx", b"not a zip")
        self.book.put("references/notes.epub", epub("Part One", "Beta Chapter", "Appendix X"))
        rows = self.book.rows()
        self.assertEqual(rows["notes.docx"]["c"], "file cannot be read")
        # "Alpha Chapter" only appears in the epub's css file, which is not read
        self.assertEqual(rows["notes.epub"]["s"], "bad")
        self.assertIn("2.1", rows["notes.epub"]["c"])


class Questions(Case):
    def test_uncovered_excluded_and_empty(self):
        self.full()
        self.book.put("questions.json", json.dumps({"questions": [{"node": "2.1"}]}))
        rows = self.book.rows()
        self.assertEqual(rows["questions"]["s"], "bad")
        self.assertEqual(rows["questions"]["c"],
                         "1 of 2 chapters have no questions: 2.2; 1 questions in total")
        self.book.put("questions.json", json.dumps({"questions": [{"node": "2.1"}],
                                                    "excludedNodes": [{"number": "2.2"}]}))
        self.assertEqual(self.book.rows()["questions"]["s"], "ok")
        self.book.put("questions.json", json.dumps({"questions": []}))
        self.assertEqual(self.book.rows()["questions"]["c"], "no questions yet")
        self.book.put("questions.json", "{broken")
        self.assertEqual(self.book.rows()["questions"]["c"], "file cannot be read")

    def test_a_node_under_the_chapter_counts(self):
        self.full()
        self.book.put("questions.json", json.dumps({"questions": [
            {"node": "2.1.1"}, {"node": "2.2.4"}]}))
        self.assertEqual(self.book.rows()["questions"]["s"], "ok")


class Parsing(unittest.TestCase):
    def test_toc_formats(self):
        text = ("# Title\n- 1 One\n- **2.1** Two  _(toc+class:h2c1)_\n| 3 | Three |\n"
                "4.2 Four\n  * 5.1. Five\nplain words\n| - | - |\n")
        self.assertEqual(ba.toc_nodes(text), [("1", "One"), ("2.1", "Two"), ("3", "Three"),
                                              ("4.2", "Four"), ("5.1", "Five")])

    def test_merge_and_upload_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.json"
            path.write_text(json.dumps([{"k": "cover", "s": "ok", "at": "", "c": ""}]))
            merged = ba.merge(["flow=" + str(path)])
            self.assertEqual(merged["v"], 1)
            self.assertEqual(merged["books"]["flow"]["rows"][0]["k"], "cover")
            self.assertRegex(merged["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class FakeClient:
    def __init__(self, stored=None):
        self.stored, self.put = stored, None

    def get_object(self, Bucket, Key):
        if self.stored is None:
            error = Exception("NoSuchKey")
            error.response = {"Error": {"Code": "NoSuchKey"}}
            raise error
        return {"Body": io.BytesIO(self.stored)}

    def put_object(self, **args):
        self.put = args


class Upload(unittest.TestCase):
    def run_upload(self, stored):
        import os
        import publish_r2
        client = FakeClient(stored)
        keep = publish_r2.make_client
        publish_r2.make_client = lambda: client
        os.environ["R2_BUCKET"] = "bucket"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "new.json"
                path.write_text(json.dumps({"v": 1, "at": "2026-11-17T10:00:00Z",
                                            "books": {"flow": {"rows": ["new"]}}}))
                ba.upload(str(path))
        finally:
            publish_r2.make_client = keep
        return client.put

    def test_first_run_and_books_not_checked_are_kept(self):
        put = self.run_upload(None)
        self.assertEqual(put["Key"], "admin/artifacts.json")
        self.assertEqual(json.loads(put["Body"])["books"], {"flow": {"rows": ["new"]}})
        old = json.dumps({"v": 1, "at": "old", "books": {
            "flow": {"rows": ["old"]}, "behave": {"rows": ["kept"]}}}).encode()
        put = self.run_upload(old)
        got = json.loads(put["Body"])
        self.assertEqual(got["books"], {"flow": {"rows": ["new"]}, "behave": {"rows": ["kept"]}})
        self.assertEqual(got["at"], "2026-11-17T10:00:00Z")
        self.assertEqual(put["ContentType"], "application/json")


if __name__ == "__main__":
    unittest.main()
