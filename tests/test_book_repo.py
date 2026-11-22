#!/usr/bin/env python3
"""Tests for tools/book_repo.py and tools/book_settings.py.
Run: python3 tests/test_book_repo.py"""

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import book_repo as br  # noqa: E402
import book_settings as bs  # noqa: E402

BUNDLE = HERE.parent / "book-repo"
BOOK = b"the book bytes"
SHA = hashlib.sha256(BOOK).hexdigest()


def node(order, number, title, role="chapter", parent=None, depth=1):
    return {"order": order, "number": number, "depth": depth, "level": depth,
            "title": title, "role": role, "parent": parent, "source": "tag:h1",
            "words": 10, "wordsTotal": 500, "children": 0}


def structure(file="Book - Author.epub", sha=SHA):
    return {"schema": "structure", "schemaVersion": "1.0.0",
            "source": {"file": file, "format": "epub", "sha256": sha, "bytes": len(BOOK)},
            "metadata": {"title": "The Book", "creators": ["An Author"]},
            "stats": {"headings": 2, "byLevel": {"1": 2}, "maxDepth": 1, "words": 20},
            "nodes": [node(1, "1", "Alpha"), node(2, "2", "Beta")]}


def write(root, files):
    for rel, content in files.items():
        path = Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        elif isinstance(content, (dict, list)):
            path.write_text(json.dumps(content, indent=1))
        else:
            path.write_text(content)


def docx(path, words):
    xml = "<w:document><w:body>%s</w:body></w:document>" % "".join(
        "<w:p><w:t>%s</w:t></w:p>" % w for w in words)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def messy_repo(root):
    write(root, {
        "references/Book - Author.epub": BOOK,
        "references/Book - Author.pdf": b"pdf",
        "references/book-notes-1-4.docx": b"x",
        "references/book-notes-1-4.epub": b"e" * 10,
        "references/book-notes-1-4-reader.epub": b"r",
        "references/book-notes-1-4.pdf": b"p",
        "references/placeholder": "",
        "book-structure/structure.json": structure(),
        "book-structure/book.json": {"schema": "book-details", "schemaVersion": "1.0.0",
                                     "title": "The Book", "sources": {}},
        "questions.json": {"id": "x"},
        "index.html": "<html>",
        "tools/set_item_version.py": "x",
        "CLAUDE.md": "x",
        ".itemrc": "3",
        "docs/extra.epub": b"docs epub",
        "README.md": "# Item template\n",
        ".gitignore": "x",
        ".github/workflows/publish-to-subject.yml": "x",
        ".github/workflows/auto-pr.yml": "old",
        ".github/workflows/fork-warning.yml": "old",
        "images/favicon.png": b"png",
        "media/a.png": b"m",
    })
    docx(Path(root) / "references/book-notes-1-4.docx", ["Alpha", "Beta"])


class Tidy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        messy_repo(self.root)
        self.log, self.warn = br.tidy(self.root, BUNDLE)

    def tearDown(self):
        self.tmp.cleanup()

    def names(self, folder="."):
        return sorted(p.name for p in (self.root / folder).iterdir() if p.name != ".git")

    def test_only_whitelisted_top_level_paths_remain(self):
        self.assertTrue(set(self.names()) <= br.WHITELIST, self.names())
        for gone in ("index.html", "tools", "CLAUDE.md", ".itemrc", "docs", "README.md"):
            self.assertFalse((self.root / gone).exists(), gone)
        for kept in ("images", "media", "questions.json", ".gitignore", "ReadMe.md"):
            self.assertTrue((self.root / kept).exists(), kept)

    def test_book_files_in_deleted_folders_are_kept(self):
        self.assertTrue((self.root / "references-other/extra.epub").is_file())

    def test_references_has_one_standard_copy_each(self):
        self.assertEqual(self.names("references"),
                         ["book.epub", "book.pdf", "notes.docx", "notes.epub", "notes.pdf"])
        self.assertEqual((self.root / "references/notes.epub").read_bytes(), b"e" * 10)
        other = self.names("references-other")
        self.assertIn("placeholder", other)
        self.assertIn("book-notes-1-4-reader.epub", other)

    def test_structure_source_follows_the_rename_and_nothing_else_changes(self):
        data = json.loads((self.root / "book-structure/structure.json").read_text())
        self.assertEqual(data["source"]["file"], "book.epub")
        expected = structure()
        expected["source"]["file"] = "book.epub"
        self.assertEqual(data, expected)

    def test_stale_sha_leaves_source_file_alone(self):
        root = Path(tempfile.mkdtemp())
        messy_repo(root)
        write(root, {"book-structure/structure.json": structure(sha="0" * 64)})
        _, warn = br.tidy(root, BUNDLE)
        data = json.loads((root / "book-structure/structure.json").read_text())
        self.assertEqual(data["source"]["file"], "Book - Author.epub")
        self.assertTrue(any("stale" in w for w in warn))

    def test_github_keeps_only_the_release_workflow_from_the_bundle(self):
        files = sorted(p.name for p in (self.root / ".github/workflows").iterdir())
        self.assertEqual(files, ["release.yml"])
        self.assertEqual((self.root / ".github/workflows/release.yml").read_bytes(),
                         (BUNDLE / ".github/workflows/release.yml").read_bytes())

    def test_user_reports_are_created_empty_and_never_overwritten(self):
        folder = self.root / "book-structure/user-reports"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(br.REPORT_FILES.values()))
        for p in folder.iterdir():
            self.assertEqual(p.read_text(), "")
        (folder / "user-verified-notes.md").write_text("verified: true\n")
        br.tidy(self.root, BUNDLE)
        self.assertEqual((folder / "user-verified-notes.md").read_text(), "verified: true\n")

    def test_second_run_changes_nothing(self):
        log, warn = br.tidy(self.root, BUNDLE)
        self.assertEqual(log, [])
        self.assertEqual(warn, [])

    def test_root_book_json_and_question_json_are_moved(self):
        root = Path(tempfile.mkdtemp())
        write(root, {"book.json": {"a": 1}, "question.json": {"b": 2},
                     "book-structure/structure.json": structure()})
        br.tidy(root, BUNDLE)
        self.assertEqual(json.loads((root / "book-structure/book.json").read_text()), {"a": 1})
        self.assertEqual(json.loads((root / "questions.json").read_text()), {"b": 2})
        self.assertFalse((root / "book.json").exists())

    def test_two_copies_of_the_same_kind_keep_the_one_the_structure_names(self):
        root = Path(tempfile.mkdtemp())
        write(root, {"references/Book - Author.epub": BOOK, "references/Other.epub": b"a" * 99,
                     "book-structure/structure.json": structure()})
        _, warn = br.tidy(root, BUNDLE)
        self.assertEqual((root / "references/book.epub").read_bytes(), BOOK)
        self.assertTrue((root / "references-other/Other.epub").is_file())
        self.assertTrue(any("2 book .epub" in w for w in warn))


class Readme(unittest.TestCase):
    def test_layout_and_status(self):
        root = Path(tempfile.mkdtemp())
        messy_repo(root)
        write(root, {"README.md": (
            "<!-- add-structure:begin -->\n# Old Title\n\nA summary.\n\n## Content structure\n\n"
            "```\n📂 x\n└── 📄 Alpha   ← 5 words\n```\n\n_Generated by add-structure on 2026-01-01 from `x`._\n"
            "<!-- add-structure:end -->\n\n# Item template\nstuff\n")})
        br.tidy(root, BUNDLE)
        write(root, {"book-structure/user-reports/user-verified-book.md": "verified: true\n",
                     "book-structure/user-reports/user-verified-notes.md": "verified: false\n",
                     "shorts.json": "{}", "book-structure/user-reports/user-verified-shorts.md": "verified: true\n"})
        br.tidy(root, BUNDLE)
        text = (root / "ReadMe.md").read_text()
        heads = [l for l in text.splitlines() if l.startswith("#")]
        self.assertEqual(heads, ["# Old Title", "## Content structure", "## Metadata"])
        self.assertIn("|Artifacts|Progress|User Verified|", text)
        self.assertIn("|book.epub|Added| ✅|", text)
        self.assertIn("|book.docx|-| - |", text)
        self.assertIn("|notes.pdf|Added| ❌|", text)
        self.assertIn("|structure.json|Added| - |", text)
        self.assertIn("|questions.json|Added| - |", text)
        self.assertIn("|shorts.json|Added| ✅|", text)
        self.assertIn("└── 📄 Alpha   ← 5 words", text)
        self.assertNotIn("Item template", text)
        self.assertIn("| Source file | `book.epub` (EPUB) |", text)
        self.assertLess(text.index("## Content structure"), text.index("## Metadata"))
        self.assertTrue(text.index("Artifacts") < text.index("## Content structure"))


class Check(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        messy_repo(self.root)
        br.tidy(self.root, BUNDLE)

    def result(self, ident):
        return {r.ids: r for r in br.check(self.root)}[ident]

    def test_clean_repo_passes_the_automated_checks(self):
        write(self.root, {"images/cover.png": b"\x89PNG\r\n\x1a\n" + b"0" * 8})
        for ident in ("1, 8", "9", "10", "13", "21"):
            self.assertEqual(self.result(ident).mark, br.PASS, self.result(ident).detail)
        self.assertEqual(self.result("15").mark, br.WARN)  # empty bank only warns
        for ident in ("11", "12", "14", "16", "20"):
            self.assertEqual(self.result(ident).mark, br.WAIT)

    def test_cover_image_is_required_and_must_be_an_image(self):
        self.assertEqual(self.result("21").mark, br.FAIL)  # none in the sample repo
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 8
        write(self.root, {"images/cover.png": b"not an image"})
        self.assertEqual(self.result("21").mark, br.FAIL)
        write(self.root, {"images/cover.png": png})
        self.assertEqual(self.result("21").mark, br.PASS)
        (self.root / "images/cover.png").unlink()
        write(self.root, {"images/cover.jpg": b"\xff\xd8\xff\xe0" + b"0" * 12})
        self.assertEqual(self.result("21").mark, br.PASS)
        (self.root / "images/cover.jpg").unlink()
        write(self.root, {"images/cover.webp": b"RIFF\x00\x00\x00\x00WEBPVP8 "})
        self.assertEqual(self.result("21").mark, br.PASS)
        write(self.root, {"images/cover.png": png})
        self.assertIn("only cover.png is used", self.result("21").detail)

    def test_cover_name_is_case_insensitive(self):
        write(self.root, {"images/cover.JPG": b"\xff\xd8\xff\xe0" + b"0" * 12})
        self.assertEqual(self.result("21").mark, br.PASS)
        self.assertIn("images/cover.JPG", self.result("21").detail)

    def test_favicon_alone_is_not_a_cover(self):
        self.assertEqual(self.result("21").mark, br.FAIL)
        self.assertTrue((self.root / "images/favicon.png").exists())

    def test_stray_file_fails_1_and_8(self):
        write(self.root, {"index.html": "x"})
        self.assertEqual(self.result("1, 8").mark, br.FAIL)

    def test_missing_notes_only_warn_in_9(self):
        (self.root / "references/notes.pdf").unlink()
        r = self.result("9")
        self.assertEqual(r.mark, br.WARN)
        self.assertIn("notes.pdf", r.detail)
        for f in ("epub", "docx"):
            (self.root / ("references/notes." + f)).unlink()
        self.assertEqual(self.result("9").mark, br.WARN)
        self.assertNotIn(br.FAIL, {r.mark for r in br.check(self.root) if r.ids in ("9", "13")})

    def test_book_of_any_one_format_is_enough(self):
        (self.root / "references/book.pdf").unlink()
        self.assertEqual(self.result("9").mark, br.PASS)
        (self.root / "references/book.epub").unlink()
        self.assertEqual(self.result("9").mark, br.FAIL)  # the book itself is required

    def test_structure_contract_errors_only_warn_in_10(self):
        data = structure(file="book.epub")
        data["nodes"][1]["role"] = "weird"
        del data["nodes"][0]["title"]
        write(self.root, {"book-structure/structure.json": data,
                          "questions.json": {"concepts": [{"id": "c1", "node": "1"}], "questions": []}})
        r = self.result("10")
        self.assertEqual(r.mark, br.WARN)
        self.assertIn("weird", r.detail)
        self.assertEqual(self.result("15").mark, br.SKIP)

    def test_changed_book_file_is_stale(self):
        (self.root / "references/book.epub").write_bytes(b"another book")
        r = self.result("10")
        self.assertEqual(r.mark, br.WARN)
        self.assertIn("stale", r.detail)

    def test_questions_that_match_pass_15(self):
        bank = {"contract": "questions", "schemaVersion": "1.0.0",
                "structure": {"sha256": SHA},
                "concepts": [{"id": "c1", "node": "1"}, {"id": "c2", "node": "2"}],
                "questions": []}
        write(self.root, {"questions.json": bank})
        self.assertEqual(self.result("15").mark, br.PASS, self.result("15").detail)
        bank["questions"] = [{"id": "q1", "node": "9"}]
        write(self.root, {"questions.json": bank})
        r = self.result("15")
        self.assertEqual(r.mark, br.FAIL)
        self.assertIn("node 9", r.detail)

    def test_no_questions_only_warns(self):
        (self.root / "questions.json").unlink()
        self.assertEqual(self.result("15").mark, br.WARN)

    def test_empty_bank_only_warns_but_filled_bank_is_strict(self):
        write(self.root, {"questions.json": {"concepts": [], "questions": []}})
        self.assertEqual(self.result("15").mark, br.WARN)
        # any content without contract, version, sha or a good node fails
        write(self.root, {"questions.json": {"concepts": [{"id": "c1", "node": "99"}], "questions": []}})
        r = self.result("15")
        self.assertEqual(r.mark, br.FAIL)
        self.assertIn("schemaVersion", r.detail)
        self.assertIn("node 99", r.detail)
        (self.root / "questions.json").write_text("{not json")
        self.assertEqual(self.result("15").mark, br.FAIL)

    def shorts(self, **change):
        card = lambda n, kind="idea", **more: {"id": "s%d" % n, "type": kind, "node": "1",
                                               "text": "Some words here.", **more}
        doc = {"contract": "shorts", "schemaVersion": "1.0.0", "structure": {"sha256": SHA},
               "groups": [{"id": "g1", "node": "1", "cards": [
                   card(1), card(2, "recall", a="The answer.")]}]}
        doc.update(change)
        write(self.root, {"shorts.json": doc})
        return doc

    def test_shorts_that_match_pass_17(self):
        self.shorts()
        self.assertEqual(self.result("17").mark, br.PASS, self.result("17").detail)
        self.assertIn("1 groups, 2 cards", self.result("17").detail)

    def test_no_shorts_only_warns_and_the_file_is_kept(self):
        self.assertEqual(self.result("17").mark, br.WARN)
        self.shorts()
        self.assertIn("shorts.json", br.WHITELIST)
        self.assertNotIn("shorts.json", self.result("1, 8").detail)

    def test_shorts_that_break_the_contract_fail_17(self):
        doc = self.shorts()
        doc["groups"][0]["cards"][1].pop("a")
        doc["groups"][0]["cards"].append({"id": "s3", "type": "idea", "node": "9", "text": "x"})
        doc["groups"].append({"id": "g2", "node": "1", "cards": [doc["groups"][0]["cards"][0]]})
        doc["structure"] = {"sha256": "bad"}
        write(self.root, {"shorts.json": doc})
        r = self.result("17")
        self.assertEqual(r.mark, br.FAIL)
        for part in ("sha256", "no answer", "node 9", "2 to 5 cards"):
            self.assertIn(part, r.detail)
        self.shorts(groups=[{"id": "g%d" % n, "node": "1", "cards": [
            {"id": "a%d" % n, "type": "idea", "node": "1", "text": "t"},
            {"id": "b%d" % n, "type": "idea", "node": "1", "text": "t"}]} for n in range(31)])
        self.assertIn("31 groups", self.result("17").detail)
        (self.root / "shorts.json").write_text("{not json")
        self.assertEqual(self.result("17").mark, br.FAIL)

    def test_missing_or_empty_notes_only_warn(self):
        (self.root / "references/notes.docx").unlink()
        self.assertEqual(self.result("13").mark, br.WARN)
        docx(self.root / "references/notes.docx", [])
        self.assertEqual(self.result("13").mark, br.WARN)

    def test_notes_missing_a_heading_fail_13(self):
        docx(self.root / "references/notes.docx", ["Alpha only"])
        r = self.result("13")
        self.assertEqual(r.mark, br.FAIL)
        self.assertIn("Beta", r.detail)

    def test_sign_offs(self):
        folder = self.root / "book-structure/user-reports"
        cases = {"verified: true\n": br.PASS, "verified: yes # ok\n": br.PASS,
                 "verified: false\n": br.REJECTED, "# only a heading\n": br.WAIT,
                 "# Review\n\n**Verified:** true\n": br.PASS, "---\nverified: true\n---\n": br.PASS,
                 "- verified: no\n": br.REJECTED, "<!-- note -->\n": br.WAIT,
                 "something else\n": br.WAIT, "": br.WAIT}
        for text, mark in cases.items():
            (folder / "user-verified-book.md").write_text(text)
            self.assertEqual(self.result("20").mark, mark, repr(text))
        (folder / "user-verified-book.md").unlink()
        self.assertEqual(self.result("20").mark, br.WAIT)

    def test_manual_items_never_make_the_run_fail(self):
        # Only the missing cover fails; the empty bank warns and the waiting ones do not fail.
        self.assertEqual({r.ids for r in br.check(self.root) if r.mark == br.FAIL}, {"21"})

    def test_cli_exit_code_and_report(self):
        report = Path(tempfile.mkdtemp()) / "r.md"
        self.assertEqual(br.main(["check", str(self.root), "--report", str(report)]), 1)
        self.assertIn("| 9 |", report.read_text())
        (self.root / "questions.json").unlink()
        self.assertEqual(br.main(["check", str(self.root), "--report", str(report)]), 1)  # no cover
        write(self.root, {"images/cover.png": b"\x89PNG\r\n\x1a\n" + b"0" * 8})
        self.assertEqual(br.main(["check", str(self.root), "--report", str(report)]), 0)

    def test_verified_node_list_is_compared_with_structure(self):
        folder = self.root / "book-structure/user-reports"
        (folder / "user-verified-structure.md").write_text(
            "# Structure\n\nverified: true\n\n## Nodes\n\n- 1 Alpha\n- 2 Gamma\n")
        r = self.result("11")
        self.assertEqual(r.mark, br.FAIL)
        self.assertIn("2 Gamma", r.detail)

    def test_verified_node_table_is_read(self):
        text = "verified: true\n\nNodes:\n\n|No|Title|\n|---|---|\n| 1 | Alpha |\n| 2.1 | Beta |\n"
        self.assertEqual(br.verified_nodes(text), [("1", "Alpha"), ("2.1", "Beta")])
        self.assertIsNone(br.verified_nodes("verified: true\n- 1 apple\n"))

    def test_old_yml_reports_are_migrated(self):
        folder = self.root / "book-structure/user-reports"
        (folder / "user-verified-notes.md").unlink()
        (folder / "user-verified-notes.yml").write_text("verified: true\n")
        (folder / "user-verified-book.yml").write_text("")
        br.tidy(self.root, BUNDLE)
        self.assertEqual((folder / "user-verified-notes.md").read_text(), "verified: true\n")
        self.assertFalse(list(folder.glob("*.yml")))


class Settings(unittest.TestCase):
    GOOD = {"private": True, "default_branch": "main", "allow_merge_commit": True,
            "allow_squash_merge": False, "allow_rebase_merge": False,
            "allow_update_branch": True, "delete_branch_on_merge": True,
            "allow_auto_merge": False, "description": None, "homepage": "",
            "topics": ["habit", "book"]}
    PROT = {"url": "u", "required_pull_request_reviews": {"required_approving_review_count": 0},
            "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False},
            "allow_deletions": {"enabled": False}}

    def rows(self, repo=None, **kw):
        merged = dict(self.GOOD, **(repo or {}))
        args = dict(immutable={"enabled": True}, protection=self.PROT,
                    secrets={"secrets": []}, variables={"variables": []})
        args.update(kw)
        return {r["setting"]: r for r in bs.rows_for(merged, ["book"], **args)}

    def test_everything_as_wanted_is_ok(self):
        self.assertTrue(all(r["ok"] for r in self.rows().values()))

    def test_each_deviation_is_reported(self):
        rows = self.rows({"private": False, "allow_squash_merge": True,
                          "description": "x", "homepage": "http://x", "allow_auto_merge": True},
                         immutable={"enabled": False},
                         secrets={"secrets": [{"name": "SUBJECT_KEY"}]},
                         variables={"variables": [{"name": "SUBJECT_REPO"}]})
        bad = sorted(k for k, r in rows.items() if not r["ok"])
        self.assertEqual(bad, sorted(["Private", "Allow squash merging", "Description", "Website",
                                      "Allow auto-merge", "Release immutability",
                                      "Actions secrets", "Actions variables"]))

    def test_wrong_topics_and_missing_protection(self):
        rows = self.rows({"topics": ["habit"]}, protection={"message": "Branch not protected"})
        self.assertFalse(rows["Topics"]["ok"])
        self.assertFalse(rows["Branch protection on main"]["ok"])

    def test_extra_branches_and_other_default_branch_only_warn(self):
        rows = {r["setting"]: r for r in bs.rows_for(
            dict(self.GOOD, default_branch="master"), ["book"], immutable={"enabled": True},
            protection=self.PROT, secrets={"secrets": []}, variables={"variables": []},
            branches=["master", "chore/x"], branch="master")}
        self.assertTrue(all(r["ok"] for r in rows.values()))
        self.assertTrue(rows["Branches"].get("warn"))
        self.assertIn("Protection: require a pull request", rows)

    def test_only_the_book_topic_is_required(self):
        self.assertTrue(self.rows({"topics": ["book"]})["Topics"]["ok"])
        self.assertTrue(self.rows({"topics": ["book", "habit", "x"]})["Topics"]["ok"])

    def test_weak_protection(self):
        weak = dict(self.PROT, enforce_admins={"enabled": False},
                    allow_force_pushes={"enabled": True},
                    required_pull_request_reviews={"required_approving_review_count": 1})
        bad = sorted(k for k, r in self.rows(protection=weak).items() if not r["ok"])
        self.assertEqual(bad, ["Protection: allow force pushes", "Protection: do not allow bypassing",
                               "Protection: require approvals"])

    def test_plan_limit_on_protection_is_a_warning_not_a_failure(self):
        rows = bs.rows_for(dict(self.GOOD), ["book", "habit"], immutable={"enabled": True},
                           protection={}, secrets={"secrets": []}, variables={"variables": []},
                           protection_unavailable=True)
        self.assertTrue(all(r["ok"] for r in rows))
        warn = [r for r in rows if r.get("warn")]
        self.assertEqual([r["setting"] for r in warn], ["Branch protection on main"])
        self.assertIn("⚠️", bs.render(rows))
        self.assertNotIn("Protection: ", bs.render(rows))
        # without the flag, no protection is still a failure
        rows = bs.rows_for(dict(self.GOOD), ["book", "habit"], immutable={"enabled": True},
                           protection={}, secrets={"secrets": []}, variables={"variables": []})
        self.assertFalse(all(r["ok"] for r in rows))

    def test_protection_gaps_only_warn_when_asked(self):
        kw = dict(immutable={"enabled": True}, secrets={"secrets": []}, variables={"variables": []})
        for prot in ({}, {"message": "Branch not protected"},
                     dict(self.PROT, enforce_admins={"enabled": False})):
            rows = bs.rows_for(dict(self.GOOD), ["book", "habit"], protection=prot,
                               protection_warn_only=True, **kw)
            self.assertTrue(all(r["ok"] for r in rows), rows)
            self.assertTrue(any(r.get("warn") for r in rows))
        good = bs.rows_for(dict(self.GOOD), ["book", "habit"], protection=self.PROT,
                           protection_warn_only=True, **kw)
        self.assertFalse(any(r.get("warn") for r in good))

    def test_other_settings_still_fail_with_warn_only_protection(self):
        rows = bs.rows_for(dict(self.GOOD, private=False), ["book", "habit"],
                           immutable={"enabled": True}, protection={}, protection_warn_only=True)
        self.assertFalse(all(r["ok"] for r in rows))

    def test_report_has_a_static_fyi_for_the_manual_settings(self):
        text = bs.render(list(self.rows().values()))
        self.assertIn("Auto-close issues", text)
        self.assertIn("Home page sidebar", text)


if __name__ == "__main__":
    unittest.main()


class ReadmeVerifiedTree(unittest.TestCase):
    def test_signed_off_tree_wins(self):
        root = Path(tempfile.mkdtemp())
        messy_repo(root)
        tree = "📂 Book\n├── [1] 📁 Intro\n│   └── [1.1] 📄 Big O   ← 12 words"
        rep = "book-structure/user-reports/user-verified-structure.md"
        write(root, {rep: "verified: true\n\n## Content structure\n\n```text\n" + tree + "\n```\n"})
        br.tidy(root, BUNDLE)
        self.assertIn("├── [1] 📁 Intro", (root / "ReadMe.md").read_text())
        root = Path(tempfile.mkdtemp())
        messy_repo(root)
        write(root, {rep: "verified: false\n\n```text\n" + tree + "\n```\n"})
        br.tidy(root, BUNDLE)
        self.assertNotIn("[1.1] 📄 Big O", (root / "ReadMe.md").read_text())


class ContractV2Tests(unittest.TestCase):
    """questions.json and shorts.json version 2: links live in book-structure/links/."""

    EXTRACTED = {"source": {"sha256": "src"}, "nodes": [
        {"number": "1", "title": "One", "role": "chapter", "wordsTotal": 500},
        {"number": "1.1", "title": "Sub", "role": "section", "wordsTotal": 100}]}
    TOC = {"schema": "toc", "children": [
        {"id": "u1", "number": "1", "title": "One", "children": [
            {"id": "u2", "number": "1.1", "title": "Sub", "children": []}]}]}

    def links(self, artifact, sha, entries):
        return {"schema": "toc-links", "artifact": artifact, "sha256": sha, "structure": "toc",
                "links": entries}

    def bank(self, **more):
        bank = {"contract": "questions", "schemaVersion": "2.0.0", "structure": {"sha256": "src"},
                "concepts": [{"id": "c1"}], "questions": [{"id": "q1"}]}
        bank.update(more)
        return bank

    def test_extractor_title_line_is_not_a_toc_node(self):
        title = {"number": "1", "title": "The Book", "depth": 1, "role": "chapter"}
        listed = [dict(n, depth=1) for n in self.EXTRACTED["nodes"]]
        extracted = dict(self.EXTRACTED, nodes=[title] + listed)
        self.assertEqual(br.toc_number_of_id(self.TOC, extracted), {"u1": "1", "u2": "1.1"})
        numbered = dict(extracted, nodes=[dict(title, displayNumber="1")] + listed)
        self.assertIsNone(br.toc_number_of_id(self.TOC, numbered))

    def test_questions_v2_pass_when_every_item_is_linked(self):
        links = self.links("quiz", "b", {"u2": {"concepts": ["c1"], "questions": ["q1"]}})
        self.assertEqual(br.check_questions_contract(
            self.bank(), self.EXTRACTED, links, self.TOC, "b", "toc"), [])

    def test_questions_v2_catch_node_unlinked_stale_and_unknown_links(self):
        bank = self.bank(questions=[{"id": "q1", "node": "1"}, {"id": "q2"}])
        links = self.links("quiz", "old", {"u2": {"concepts": ["c1"], "questions": ["q1"]},
                                           "nope": {"concepts": [], "questions": []}})
        text = " | ".join(br.check_questions_contract(
            bank, self.EXTRACTED, links, self.TOC, "b", "toc"))
        for part in ("still has a node", "q2 is in no link entry", "stale", "nope is not a node"):
            self.assertIn(part, text)

    def test_questions_v2_without_a_link_file_fail(self):
        text = " | ".join(br.check_questions_contract(
            self.bank(), self.EXTRACTED, None, self.TOC, "b", "toc"))
        self.assertIn("links/quiz.json is missing", text)

    def shorts(self, **more):
        doc = {"contract": "shorts", "schemaVersion": "2.0.0", "structure": {"sha256": "src"},
               "groups": [{"id": "g1", "cards": [
                   {"id": "s1", "type": "idea", "text": "Words."},
                   {"id": "s2", "type": "recall", "text": "Q?", "a": "A."}]}]}
        doc.update(more)
        return doc

    def test_shorts_v2_pass_and_catch_a_node_or_a_missing_link(self):
        links = self.links("shorts", "s", {"u1": {"groups": ["g1"], "cards": ["s1", "s2"]}})
        self.assertEqual(br.check_shorts_contract(
            self.shorts(), self.EXTRACTED, links, self.TOC, "s", "toc"), [])
        doc = self.shorts()
        doc["groups"][0]["node"] = "1"
        links = self.links("shorts", "s", {"u1": {"groups": ["g1"], "cards": ["s1"]}})
        text = " | ".join(br.check_shorts_contract(doc, self.EXTRACTED, links, self.TOC, "s", "toc"))
        self.assertIn("group g1 still has a node", text)
        self.assertIn("card s2 is in no link entry", text)
