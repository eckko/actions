#!/usr/bin/env python3
"""Tests for tools/sync_template.py. Run: python3 tests/test_sync_template.py"""

import contextlib
import hashlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import sync_template as sync  # noqa: E402


def write(root, files):
    for rel, text in files.items():
        path = Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def snapshot(root):
    """{relative path: content hash} of every file under root."""
    found = {}
    for current, _dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(current, name)
            rel = os.path.relpath(full, root)
            found[rel] = hashlib.sha256(Path(full).read_bytes()).hexdigest()
    return found


def run(argv):
    """Run main(); returns (exit message or None, printed output)."""
    out = io.StringIO()
    message = None
    with contextlib.redirect_stdout(out):
        try:
            sync.main(argv)
        except SystemExit as error:
            message = str(error.code)
    return message, out.getvalue()


DATA = {
    "questions.json": '{"book": "mine"}',
    "references/book.epub": "epub bytes",
    "media/front/cover.enc": "cipher",
    "images/page.png": "png",
    "data/manifest.enc": "manifest",
    "data/ch/c1.enc": "chapter",
    "book-structure/chapters.json": "[]",
    "docs/book.epub": "docs epub",
    "CLAUDE.md": "this book's notes",
    "item-version": "3.1.0",
}


class SyncTemplateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.target = os.path.join(self._tmp.name, "target")
        self.template = os.path.join(self._tmp.name, "template")
        write(self.target, DATA)
        write(self.target, {
            ".git/HEAD": "ref: refs/heads/main",
            "index.html": "old page",
            "css/old.css": "old css",
            ".github/workflows/old.yml": "old workflow",
            "README.md": "old readme",
            "keep-me-not/nested/file.txt": "nested",
        })
        write(self.template, {
            ".git/HEAD": "template git",
            "index.html": "new page",
            "js/app.js": "app",
            ".github/workflows/new.yml": "new workflow",
            "README.md": "old readme",
            # the template has its own copies at data paths: must be ignored
            "questions.json": "sample questions",
            "images/default.png": "default image",
            "CLAUDE.md": "template notes",
            "item-version": "3",
            "media/sample.enc": "sample",
        })

    def test_replaces_non_data_and_keeps_data(self):
        before = snapshot(self.target)
        message, output = run([self.target, self.template])
        self.assertIsNone(message)
        after = snapshot(self.target)

        for rel, text in DATA.items():  # every data file is untouched
            self.assertEqual(Path(self.target, rel).read_text(), text)
        self.assertNotIn("images/default.png", after)
        self.assertNotIn("media/sample.enc", after)

        self.assertEqual(Path(self.target, "index.html").read_text(),
                         "new page")
        self.assertEqual(Path(self.target, "js/app.js").read_text(), "app")
        self.assertTrue(Path(self.target, ".github/workflows/new.yml").exists())
        self.assertFalse(Path(self.target, ".github/workflows/old.yml").exists())
        self.assertFalse(Path(self.target, "css").exists())  # emptied folder
        self.assertFalse(Path(self.target, "keep-me-not").exists())
        self.assertEqual(Path(self.target, ".git/HEAD").read_text(),
                         "ref: refs/heads/main")
        self.assertIn("added=2 changed=1 deleted=3", output)
        self.assertNotEqual(before, after)

    def test_dry_run_changes_nothing(self):
        before = snapshot(self.target)
        message, output = run([self.target, self.template, "--dry-run"])
        self.assertIsNone(message)
        self.assertEqual(snapshot(self.target), before)
        self.assertIn("dry run", output)
        self.assertIn("delete: css/old.css", output)

    def test_second_run_is_a_no_op(self):
        run([self.target, self.template])
        message, output = run([self.target, self.template])
        self.assertIsNone(message)
        self.assertIn("added=0 changed=0 deleted=0", output)

    def test_extra_keep_path(self):
        run([self.target, self.template, "--keep", "css"])
        self.assertEqual(Path(self.target, "css/old.css").read_text(),
                         "old css")

    def test_keep_value_carries_one_line_into_the_new_file(self):
        write(self.target, {".github/workflows/publish.yml":
                            "env:\n  BOOK_EPUB: references/Mine.epub\n"
                            "  NOTES_EPUB: references/mine-notes.epub\n"
                            "  TAG: 1\n"})
        write(self.template, {".github/workflows/publish.yml":
                              "env:\n  BOOK_EPUB: references/book.epub\n"
                              "  NOTES_EPUB: references/notes.epub\n"
                              "  TAG: 2\n"})
        message, output = run([self.target, self.template,
                               "--keep-value", ".github/workflows/publish.yml:BOOK_EPUB",
                               "--keep-value", ".github/workflows/publish.yml:NOTES_EPUB"])
        self.assertIsNone(message)
        self.assertEqual(
            Path(self.target, ".github/workflows/publish.yml").read_text(),
            "env:\n  BOOK_EPUB: references/Mine.epub\n"
            "  NOTES_EPUB: references/mine-notes.epub\n  TAG: 2\n")
        self.assertIn("kept value:", output)

    def test_keep_value_alone_is_not_a_change(self):
        text = "BOOK_EPUB: references/Mine.epub\n"
        write(self.target, {"p.yml": text})
        write(self.template, {"p.yml": "BOOK_EPUB: references/book.epub\n"})
        _, output = run([self.target, self.template,
                         "--keep-value", "p.yml:BOOK_EPUB"])
        self.assertEqual(Path(self.target, "p.yml").read_text(), text)
        self.assertNotIn("replace: p.yml", output)

    def test_keep_value_needs_path_and_key(self):
        message, _ = run([self.target, self.template, "--keep-value", "nokey"])
        self.assertIn("PATH:KEY", message)

    def test_file_where_template_has_folder(self):
        write(self.target, {"scripts": "a file"})
        write(self.template, {"scripts/run.sh": "echo"})
        message, _ = run([self.target, self.template])
        self.assertIsNone(message)
        self.assertEqual(Path(self.target, "scripts/run.sh").read_text(),
                         "echo")

    def test_refuses_unsafe_input(self):
        plain = os.path.join(self._tmp.name, "plain")
        os.makedirs(plain)
        message, _ = run([plain, self.template])
        self.assertIn("not a git checkout", message)
        message, _ = run([self.target, self.target])
        self.assertIn("same folder", message)
        for bad in ("../x", "/etc", "a/../b", ".git", ""):
            message, _ = run([self.target, self.template, "--keep", bad])
            self.assertIn("not a safe", message or "", bad)

    def test_report_lists_the_changes(self):
        report = os.path.join(self._tmp.name, "report.md")
        run([self.target, self.template, "--dry-run", "--report", report])
        text = Path(report).read_text()
        self.assertIn("**2** added, **1** replaced, **3** deleted", text)
        self.assertIn("`css/old.css`", text)
        self.assertIn("`questions.json`", text)  # listed as never touched


if __name__ == "__main__":
    unittest.main()
