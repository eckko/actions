#!/usr/bin/env python3
"""Tests for tools/book_artifacts.py. Run: python3 tests/test_book_artifacts.py"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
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
TOC = "verified: true\n# Verified\n\nNodes\n" + "\n".join(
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

    def describe(self, name="flow", **args):
        return ba.describe(ba.GitRepo(self.dir), name, **args)


def structure_json():
    return json.dumps({"nodes": NODES})


def bank(**extra):
    out = {"questions": [{"id": "q1", "node": "2.1", "q": "x"},
                         {"id": "q2", "unitTitle": "Beta Chapter", "q": "y"}]}
    out.update(extra)
    return json.dumps(out)


def shorts(**extra):
    card = lambda n, kind="idea", **more: {"id": "s%d" % n, "type": kind, "node": "2.1",
                                           "text": "Some words here.", **more}
    out = {"contract": "shorts", "schemaVersion": "1.0.0", "groups": [
        {"id": "g1", "node": "2.1", "cards": [card(1), card(2, "recall", a="Yes.")]}]}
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
        b.put("shorts.json", shorts(), "2026-03-06")
        b.git("tag", "-a", "v1.2.0", "-m", "v", day="2026-03-07")
        return b.rows()


class EmptyBook(Case):
    def test_nothing_added(self):
        self.book.put("README.md", "x")
        rows = self.book.rows()
        self.assertEqual(list(rows), list(ba.ARTIFACTS))
        self.assertEqual({k: r["s"] for k, r in rows.items()}, {
            "cover": "bad", "book.epub": "bad", "book.pdf": "bad",
            "user-verified-structure.md": "bad", "TOC": "bad", "notes.pdf": "bad",
            "notes.epub": "bad", "notes.docx": "bad", "questions": "bad", "shorts.json": "na",
            "latest tag": "na",
            "latest commit": "ok"})
        self.assertEqual(rows["user-verified-structure.md"]["c"], "file missing")


class BookFileAnyFormat(Case):
    """One of book.pdf, book.epub or book.docx is enough."""

    def rows_with(self, *names):
        self.book.put("README.md", "x")
        for n in names:
            self.book.put("references/" + n, b"x", "2026-02-03")
        return self.book.rows()

    def test_missing_pdf_is_not_wrong_when_an_epub_exists(self):
        rows = self.rows_with("book.epub")
        self.assertEqual(rows["book.epub"]["s"], "ok")
        self.assertEqual(rows["book.pdf"]["s"], "na")
        self.assertIn("book.epub", rows["book.pdf"]["c"])

    def test_missing_epub_is_not_wrong_when_a_pdf_exists(self):
        rows = self.rows_with("book.pdf")
        self.assertEqual(rows["book.epub"]["s"], "na")
        self.assertEqual(rows["book.pdf"]["s"], "ok")

    def test_a_docx_alone_is_enough(self):
        rows = self.rows_with("book.docx")
        self.assertEqual(rows["book.epub"]["s"], "na")
        self.assertEqual(rows["book.pdf"]["s"], "na")

    def test_no_book_file_at_all_is_wrong(self):
        rows = self.rows_with()
        self.assertEqual(rows["book.epub"]["s"], "bad")
        self.assertEqual(rows["book.pdf"]["s"], "bad")


class Everything(Case):
    def test_all_green(self):
        rows = self.full()
        self.assertEqual({k: r["s"] for k, r in rows.items()}, {k: "ok" for k in ba.ARTIFACTS})
        self.assertEqual(rows["cover"]["c"], "images/cover.PNG")        # any letter case
        self.assertEqual(rows["cover"]["at"], "2026-02-01")
        self.assertEqual(rows["book.pdf"]["at"], "2026-02-03")
        self.assertEqual(rows["user-verified-structure.md"]["c"], "verified: 10 lines, 7 TOC nodes")
        self.assertEqual(rows["TOC"]["at"], "2026-03-05")               # later of the two files
        self.assertEqual(rows["notes.docx"]["at"], "2026-03-05")
        self.assertEqual(rows["notes.docx"]["c"], "all 4 chapters found")  # part, 2 chapters, appendix
        self.assertEqual(rows["questions"]["c"], "all 2 chapters covered; 2 questions in total")
        self.assertEqual(rows["latest tag"]["v"], "v1.2.0")
        self.assertEqual(rows["latest tag"]["at"], "2026-03-07")
        self.assertEqual(rows["latest commit"]["s"], "ok")
        self.assertEqual(rows["latest commit"]["at"], "2026-03-06")
        self.assertEqual(rows["latest commit"]["c"], "add shorts.json")
        self.assertRegex(rows["latest commit"]["v"], r"^[0-9a-f]{7,}$")


class Verified(Case):
    def verified(self, text):
        if not (self.book.dir / "questions.json").exists():
            self.full()
        self.book.put(ba.VERIFIED, text, "2026-04-01")
        return self.book.rows()

    def test_flag_decides(self):
        # the flag on the first line is a green tick, whatever else the file holds
        rows = self.verified("verified: true\n")
        self.assertEqual(rows["user-verified-structure.md"]["s"], "ok")
        rows = self.verified("\n  Verified:  TRUE \n" + TOC.split("\n", 1)[1])
        self.assertEqual(rows["user-verified-structure.md"]["s"], "ok")
        # no flag: grey (pending review) when the file holds a TOC, red when it holds none
        ten = "\n".join("- %d Item" % n for n in range(1, 11))
        for text, state in (("", "bad"), ("# Notes\nno toc yet\n", "bad"), (ten, "na"),
                            (ten + "\n- 11 Item", "na"), ("verified: false\n" + ten, "na"),
                            ("# Verified\nverified: true\n" + ten, "na")):
            rows = self.verified(text)
            self.assertEqual(rows["user-verified-structure.md"]["s"], state, text[:20])
            for key in ("TOC", "notes.pdf", "questions"):
                self.assertEqual(rows[key]["s"], "na", key)

    def test_toc_reads_extracted_structure_when_structure_is_the_contract(self):
        b = self.book
        b.put(ba.VERIFIED, TOC, "2026-03-05")
        b.put(ba.EXTRACTED, structure_json(), "2026-03-01")
        # structure.json is the user's TOC contract (a tree), not the extractor's nodes
        b.put(ba.STRUCTURE, json.dumps({"schema": "toc", "children": []}), "2026-03-09")
        rows = b.rows()
        self.assertEqual(rows["TOC"]["s"], "ok", rows["TOC"]["c"])

    def test_toc_follows_the_contract_when_it_has_nodes(self):
        b = self.book
        b.put(ba.VERIFIED, TOC, "2026-03-05")
        # the extractor titles its headings "PART 1: ..." / "Chapter 1: ..."; the contract holds the user's titles
        ext = [dict(n, title=("Part 1: " + n["title"]) if n["role"] == "part" else n["title"]) for n in NODES]
        b.put(ba.EXTRACTED, json.dumps({"nodes": ext}), "2026-03-01")

        def tree(items):
            return [{"id": "x" + n["number"], "number": n["number"], "title": n["title"],
                     "children": tree(n["children"]) if "children" in n else []} for n in items]
        contract = [{"id": "a", "number": "I", "title": "Title Page", "children": []},
                    {"id": "b", "number": "II", "title": "Part One", "children": [
                        {"id": "c", "number": "II.1", "title": "Alpha Chapter", "children": [
                            {"id": "d", "number": "II.1.1", "title": "Sub A", "children": []}]},
                        {"id": "e", "number": "II.2", "title": "Beta Chapter", "children": []}]},
                    {"id": "f", "number": "III", "title": "Appendix X", "children": []},
                    {"id": "g", "number": "IV", "title": "Index", "children": []}]
        b.put(ba.STRUCTURE, json.dumps({"schema": "toc", "children": contract}), "2026-03-09")
        rows = b.rows()
        self.assertEqual(rows["TOC"]["s"], "ok", rows["TOC"]["c"])

    def test_toc_contract_without_the_book_title_line(self):
        b = self.book
        # the verified tree lists the book's title line first; the contract has no node for it
        lead = [node("1", "My Book", "front", words=0)]
        shifted = [dict(n, number=".".join([str(int(n["number"].split(".")[0]) + 1)] + n["number"].split(".")[1:]))
                   for n in NODES]
        b.put(ba.VERIFIED, "verified: true\n" + "\n".join(
            "- %s %s" % (n["number"], n["title"]) for n in lead + shifted) + "\n", "2026-03-05")
        b.put(ba.EXTRACTED, json.dumps({"nodes": lead + shifted}), "2026-03-01")
        contract = [{"id": "a", "title": "Title Page", "children": []},
                    {"id": "b", "title": "Part One", "children": [
                        {"id": "c", "title": "Alpha Chapter", "children": [
                            {"id": "d", "title": "Sub A", "children": []}]},
                        {"id": "e", "title": "Beta Chapter", "children": []}]},
                    {"id": "f", "title": "Appendix X", "children": []},
                    {"id": "g", "title": "Index", "children": []}]
        b.put(ba.STRUCTURE, json.dumps({"schema": "toc", "children": contract}), "2026-03-09")
        rows = b.rows()
        self.assertEqual(rows["TOC"]["s"], "ok", rows["TOC"]["c"])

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


class Shorts(Case):
    def test_missing_is_not_written_yet_and_a_good_file_is_ok(self):
        self.full()
        self.assertEqual(self.book.rows()["shorts.json"]["c"], "1 groups, 2 cards; not signed off yet")
        self.assertEqual(self.book.rows()["shorts.json"]["at"], "2026-03-06")
        self.book.put("book-structure/user-reports/user-verified-shorts.md", "verified: true\n")
        self.assertEqual(self.book.rows()["shorts.json"]["c"], "1 groups, 2 cards; signed off by you")
        (self.book.dir / "shorts.json").unlink()
        self.book.put("README.md", "x")
        row = self.book.rows()["shorts.json"]
        self.assertEqual((row["s"], row["c"]), ("na", "not written yet"))

    def test_a_file_that_breaks_the_contract_is_bad(self):
        self.full()
        self.book.put("shorts.json", shorts(contract="questions"))
        row = self.book.rows()["shorts.json"]
        self.assertEqual(row["s"], "bad")
        self.assertIn("contract must be 'shorts'", row["c"])
        self.book.put("shorts.json", shorts(groups=[]))
        self.assertIn("no groups", self.book.rows()["shorts.json"]["c"])
        self.book.put("shorts.json", "{broken")
        self.assertEqual(self.book.rows()["shorts.json"]["c"], "file cannot be read")


class Parsing(unittest.TestCase):
    def test_toc_formats(self):
        text = ("# Title\n- 1 One\n- **2.1** Two  _(toc+class:h2c1)_\n| 3 | Three |\n"
                "4.2 Four\n  * 5.1. Five\nplain words\n| - | - |\n")
        self.assertEqual(ba.toc_nodes(text), [("1", "One"), ("2.1", "Two"), ("3", "Three"),
                                              ("4.2", "Four"), ("5.1", "Five")])

class Describe(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.book = Book(self._tmp.name)

    def test_describe_name_authors_topics_sha(self):
        b = self.book
        b.put(ba.STRUCTURE, json.dumps({"metadata": {"title": "From Structure"}, "nodes": NODES}))
        b.put(ba.DETAILS, json.dumps({"title": " The Flow ", "authors": ["A One", " ", "B Two", 3]}))
        got = b.describe(topics=["book", "habit", ""], owner="eckko", branch="main", private=True,
                         now=datetime(2026, 11, 17, 9, 30, 5, tzinfo=timezone.utc))
        self.assertEqual(got["repo"], "flow")
        self.assertEqual(got["name"], "The Flow")
        self.assertEqual(got["url"], "https://github.com/eckko/flow")
        self.assertEqual(got["authors"], ["A One", "B Two"])
        self.assertEqual((got["branch"], got["private"]), ("main", True))
        self.assertEqual(got["topics"], ["book", "habit"])
        self.assertRegex(got["sha"], r"^[0-9a-f]{40}$")
        self.assertEqual(got["sha"], ba.GitRepo(b.dir).head())
        self.assertEqual(got["checked"], "2026-11-17T09:30:05Z")
        self.assertEqual([r["k"] for r in got["rows"]], list(ba.ARTIFACTS))

    def test_describe_name_falls_back_and_bad_files_are_ignored(self):
        b = self.book
        b.put("images/cover.png", b"x")
        self.assertEqual(b.describe("flow")["name"], "flow")            # nothing to read
        self.assertEqual(b.describe("flow")["authors"], [])
        self.assertEqual(b.describe("flow")["url"], "")                 # no owner, no origin
        self.assertEqual((b.describe("flow")["branch"], b.describe("flow")["private"]), ("", None))
        b.put(ba.DETAILS, "{nope")
        self.assertEqual(b.describe("flow")["name"], "flow")            # unreadable book.json
        b.put(ba.STRUCTURE, json.dumps({"metadata": {"title": "From Structure"}, "nodes": []}))
        self.assertEqual(b.describe("flow")["name"], "From Structure")  # structure.json next
        b.put(ba.DETAILS, json.dumps({"title": "  ", "authors": "A One"}))
        got = b.describe("flow")
        self.assertEqual((got["name"], got["authors"]), ("From Structure", []))
        b.git("remote", "add", "origin", "https://github.com/eckko/flow.git")
        self.assertEqual(b.describe("flow")["url"], "https://github.com/eckko/flow")

class Merge(unittest.TestCase):
    def test_github_url(self):
        for origin in ("https://github.com/eckko/flow", "https://github.com/eckko/flow.git",
                       "git@github.com:eckko/flow.git"):
            self.assertEqual(ba.github_url(origin), "https://github.com/eckko/flow")
        self.assertEqual(ba.github_url("https://example.com/eckko/flow"), "")
        self.assertEqual(ba.github_url(""), "")

    def test_merge_and_upload_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "a.json"
            old.write_text(json.dumps([{"k": "cover", "s": "ok", "at": "", "c": ""}]))
            new = Path(tmp) / "b.json"
            book = {"repo": "behave", "name": "Behave", "url": "u", "authors": ["R S"],
                    "topics": ["book"], "sha": "abc", "checked": "2026-11-17T10:00:00Z",
                    "rows": [{"k": "cover", "s": "bad", "at": "", "c": ""}]}
            new.write_text(json.dumps(book))
            merged = ba.merge(["flow=" + str(old), "behave=" + str(new)])
            self.assertEqual(merged["v"], 1)
            self.assertEqual(merged["books"]["flow"],           # the old rows-only format
                             {"rows": [{"k": "cover", "s": "ok", "at": "", "c": ""}]})
            self.assertEqual(merged["books"]["behave"], book)   # the new format is kept whole
            self.assertRegex(merged["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            bad = Path(tmp) / "c.json"
            bad.write_text(json.dumps({"repo": "x"}))
            with self.assertRaises(ValueError):
                ba.merge(["x=" + str(bad)])


class Summary(unittest.TestCase):
    def test_counts_and_bad_rows(self):
        def r(k, s):
            return {"k": k, "s": s, "at": "", "c": ""}
        doc = {"books": {
            "b-book": {"name": "B | Book", "rows": [r("cover", "ok"), r("TOC", "bad"), r("notes.pdf", "bad"), r("questions", "na")]},
            "a-book": {"rows": [r("cover", "ok")]}}}
        lines = ba.summary(doc).splitlines()
        self.assertEqual(lines[2], "| `a-book` | a-book | 1 | 0 | 0 | - |")
        self.assertEqual(lines[3], "| `b-book` | B / Book | 1 | 2 | 1 | TOC, notes.pdf |")
        self.assertEqual(ba.summary({}).count("\n"), 1)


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


class Previous(unittest.TestCase):
    def book(self, **marks):
        return {"checked": "2026-11-10T09:00:00Z",
                "rows": [{"k": k, "s": v} for k, v in marks.items()]}

    def test_a_change_keeps_the_old_statuses(self):
        got = ba.with_previous(self.book(cover="bad", TOC="na"),
                               {"checked": "2026-11-17T09:00:00Z",
                                "rows": [{"k": "cover", "s": "ok"}, {"k": "TOC", "s": "na"}]})
        self.assertEqual(got["prev"], {"cover": "bad", "TOC": "na"})
        self.assertEqual(got["prevAt"], "2026-11-10T09:00:00Z")

    def test_no_change_keeps_the_earlier_prev(self):
        old = dict(self.book(cover="ok"), prev={"cover": "bad"}, prevAt="2026-11-01")
        got = ba.with_previous(old, self.book(cover="ok"))
        self.assertEqual((got["prev"], got["prevAt"]), ({"cover": "bad"}, "2026-11-01"))

    def test_first_run_and_odd_data(self):
        new = self.book(cover="ok")
        self.assertEqual(ba.with_previous(None, new), new)
        self.assertEqual(ba.with_previous(self.book(cover="ok"), new), new)
        self.assertEqual(ba.with_previous({"rows": ["old"]}, {"rows": ["new"]}),
                         {"rows": ["new"]})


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


class TreeExport(unittest.TestCase):
    def test_tree_numbers_follow_position(self):
        text = ("verified: true\n```text\n\U0001F4C2 book\n├── \U0001F4C4 Title\n"
                "├── [1] \U0001F4C2 Intro   ← 9 words\n│   ├── [1.1] \U0001F4C4 Big O   ← 3 words\n"
                "│   └── [1.2] \U0001F4C4 Next\n└── [2] \U0001F4C2 Arrays\n```\n")
        self.assertEqual(ba.toc_nodes(text), [
            ("1", "Title"), ("2", "Intro"), ("2.1", "Big O"), ("2.2", "Next"), ("3", "Arrays")])

    def test_roman_part_labels_are_not_part_of_the_title(self):
        text = ("verified: true\n```text\n\U0001F4C2 book\n├── [0] \U0001F4C2 Introduction\n"
                "│   └── [0.1] \U0001F4C4 Instructor\n├── [I] \U0001F4C2 RESUMES AND HIRING\n"
                "│   ├── [I.1] \U0001F4C2 Why Resumes Matter\n│   │   └── [I.1.1] \U0001F4C4 The Goal\n"
                "│   └── [I.2] \U0001F4C4 Next\n└── [II] \U0001F4C2 Second\n```\n")
        self.assertEqual(ba.toc_nodes(text), [
            ("1", "Introduction"), ("1.1", "Instructor"), ("2", "RESUMES AND HIRING"),
            ("2.1", "Why Resumes Matter"), ("2.1.1", "The Goal"), ("2.2", "Next"), ("3", "Second")])

    def test_pdf_page_notes_are_not_part_of_the_title(self):
        text = ("verified: true\n```text\n\U0001F4C2 book\n├── \U0001F4C4 Cover \u00b7 PDF p. 1\n"
                "├── [0] \U0001F4C2 Introduction \u00b7 PDF p. 9\n"
                "│   └── [0.1] \U0001F4C4 How It Started \u00b7 PDF p. 9   ← 3 words\n"
                "├── [1] \U0001F4C2 Notes \u00b7 PDF pp. xii-xiv\n"
                "└── [2] \U0001F4C4 A \u00b7 B, and PDF pages\n```\n")
        self.assertEqual(ba.toc_nodes(text), [
            ("1", "Cover"), ("2", "Introduction"), ("2.1", "How It Started"), ("3", "Notes"),
            ("4", "A \u00b7 B, and PDF pages")])

    def test_pdf_page_notes_in_a_numbered_list(self):
        text = "- 1 One \u00b7 PDF p. 3\n- **1.1** Two \u00b7 PDF p. 12  _(toc+class:h2c1)_\n"
        self.assertEqual(ba.toc_nodes(text), [("1", "One"), ("1.1", "Two")])


if __name__ == "__main__":
    unittest.main()
