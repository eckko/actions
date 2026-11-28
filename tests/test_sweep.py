#!/usr/bin/env python3
"""Tests for tools/sweep.sh with a fake `gh`. Run: python3 tests/test_sweep.py"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "tools" / "sweep.sh"


@unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq")
class Sweep(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.fake = self.tmp / "fake"
        (self.fake / "pr").mkdir(parents=True)
        self.out = self.tmp / "out"
        self.write("books.txt", "alpha\nbeta\ngamma\n")

    def write(self, name, text):
        (self.fake / name).write_text(text)

    def run_sweep(self, **extra):
        env = dict(os.environ, OWNER="me", TOPICS="habit social", PIPELINE_REPO="me/actions",
                   GH_TOKEN="x", FAKE_DIR=str(self.fake), OUT=str(self.out),
                   POLL_SECONDS="0", WAIT_MAX_SECONDS="0",
                   PATH=str(HERE / "fake") + os.pathsep + os.environ["PATH"])
        env.pop("STEP", None)
        env.update(extra)
        result = subprocess.run(["bash", str(SCRIPT)], env=env,
                                capture_output=True, text=True)
        rows = {}
        results = self.out / "results.tsv"
        if results.exists():
            for line in results.read_text().splitlines():
                name, state, run, pr = line.split("\t")
                rows[name] = (state, run, pr)
        summary = (self.out / "summary.md").read_text() if (self.out / "summary.md").exists() else ""
        return result, rows, summary

    def started(self):
        path = self.fake / "started.log"
        return path.read_text().split() if path.exists() else []

    def test_all_succeed_with_pull_requests(self):
        self.write("pr/alpha", "https://example/pr/alpha")
        result, rows, summary = self.run_sweep(DRY_RUN="false", BATCH="2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({k: v[0] for k, v in rows.items()},
                         {"alpha": "success", "beta": "success", "gamma": "success"})
        self.assertEqual(rows["alpha"][2], "https://example/pr/alpha")
        self.assertIn("**3** of **3**", summary)
        self.assertIn("[PR](https://example/pr/alpha)", summary)

    def test_summary_counts_updated_books_and_ignores_old_pull_requests(self):
        self.write("pr/alpha", "https://example/pr/alpha")
        result, rows, summary = self.run_sweep(DRY_RUN="false", BATCH="3")
        self.assertIn("**1** book(s) were updated", summary)
        self.assertIn("**2** needed no change", summary)
        result, rows, summary = self.run_sweep(DRY_RUN="false", FAKE_PR_CREATED="2000-01-01T00:00:00Z")
        self.assertEqual(rows["alpha"][2], "")
        self.assertIn("**0** book(s) were updated", summary)

    def test_dry_run_is_the_default_and_has_no_pull_requests(self):
        self.write("pr/alpha", "https://example/pr/alpha")
        result, rows, summary = self.run_sweep()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(rows["alpha"][2], "")
        self.assertIn("(dry run)", summary)
        self.assertIn("Nothing was changed", summary)

    def test_a_failure_does_not_stop_the_others_and_fails_the_job(self):
        self.write("fail.txt", "beta\n")
        result, rows, summary = self.run_sweep(DRY_RUN="false", BATCH="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(rows["beta"][0], "failure")
        self.assertEqual(rows["gamma"][0], "success")
        self.assertIn("**1** did not", summary)

    def test_all_runs_every_book_except_sanskrit(self):
        items = [{"name": "alpha", "topics": ["book", "habit"]},
                 {"name": "beta", "topics": ["book", "sanskrit"]},
                 {"name": "gamma", "topics": ["book"]},
                 {"name": "delta"}]
        self.write("items.json", json.dumps({"items": items}))
        result, rows, summary = self.run_sweep(TOPICS="all", DRY_RUN="false", BATCH="2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(sorted(rows), ["alpha", "delta", "gamma"])
        self.assertIn("all (except topic sanskrit)", summary)
        api = (self.fake / "api.log").read_text()
        self.assertIn("topic:book+user:me", api)
        self.assertNotIn("topic:all", api)

    def test_a_refused_start_is_reported(self):
        self.write("nostart.txt", "gamma\n")
        result, rows, _ = self.run_sweep()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(rows["gamma"][0], "not started")
        self.assertNotIn("gamma", self.started())

    def test_a_run_that_never_finishes_times_out(self):
        self.write("hang.txt", "alpha\n")
        result, rows, _ = self.run_sweep()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(rows["alpha"][0], "timed out")

    def test_refresh_library_starts_one_run_for_all_the_books(self):
        result, rows, summary = self.run_sweep(STEP="refresh-library", DRY_RUN="false")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (self.fake / "args.log").read_text().splitlines()
        self.assertEqual(len(args), 1)
        self.assertIn("refresh-library.yml", args[0])
        self.assertIn("books=alpha beta gamma", args[0])
        self.assertIn("force=false", args[0])
        self.assertIn("dry_run=false", args[0])
        self.assertNotIn("repo=", args[0])
        self.assertEqual({k: v[0] for k, v in rows.items()},
                         {"alpha": "success", "beta": "success", "gamma": "success"})
        self.assertEqual({v[2] for v in rows.values()}, {""})
        self.assertEqual(len({v[1] for v in rows.values()}), 1)
        self.assertIn(": refresh-library", summary)
        self.assertIn("One Refresh library run", summary)

    def test_refresh_library_passes_force_and_dry_run(self):
        result, _, summary = self.run_sweep(STEP="refresh-library", FORCE="true")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (self.fake / "args.log").read_text()
        self.assertIn("force=true", args)
        self.assertIn("dry_run=true", args)
        self.assertIn("(dry run)", summary)

    def test_refresh_library_failure_marks_every_book(self):
        self.write("fail.txt", "alpha beta gamma\n")
        result, rows, _ = self.run_sweep(STEP="refresh-library", DRY_RUN="false")
        self.assertEqual(result.returncode, 1)
        self.assertEqual({v[0] for v in rows.values()}, {"failure"})

    def test_refresh_library_refused_start_is_reported(self):
        self.write("nostart.txt", "alpha beta gamma\n")
        result, rows, _ = self.run_sweep(STEP="refresh-library")
        self.assertEqual(result.returncode, 1)
        self.assertEqual({v[0] for v in rows.values()}, {"not started"})

    def test_refresh_library_respects_only(self):
        self.run_sweep(STEP="refresh-library", ONLY="beta,alpha")
        self.assertIn("books=alpha beta", (self.fake / "args.log").read_text())

    def test_book_status_starts_one_run_for_all_the_books(self):
        result, rows, summary = self.run_sweep(STEP="book-status", DRY_RUN="false")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (self.fake / "args.log").read_text().splitlines()
        self.assertEqual(len(args), 1)
        self.assertIn("book-status.yml", args[0])
        self.assertIn("repo=alpha beta gamma", args[0])
        self.assertIn("dry_run=false", args[0])
        self.assertNotIn("books=", args[0])
        self.assertNotIn("force=", args[0])
        self.assertEqual({k: v[0] for k, v in rows.items()},
                         {"alpha": "success", "beta": "success", "gamma": "success"})
        self.assertEqual({v[2] for v in rows.values()}, {""})
        self.assertEqual(len({v[1] for v in rows.values()}), 1)
        self.assertIn(": book-status", summary)
        self.assertIn("One Book status run", summary)

    def test_book_status_run_title_cut_by_github_is_still_found(self):
        """75 books make a run title over 512 characters, which GitHub cuts to 509 plus "..."."""
        names = ["a-long-book-name-number-%02d" % i for i in range(40)]
        self.write("books.txt", "\n".join(names) + "\n")
        result, rows, summary = self.run_sweep(STEP="book-status", DRY_RUN="false")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({v[0] for v in rows.values()}, {"success"})
        self.assertEqual(len(rows), 40)

    def test_book_status_dry_run_and_only(self):
        result, _, summary = self.run_sweep(STEP="book-status", ONLY="beta,alpha")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (self.fake / "args.log").read_text()
        self.assertIn("repo=alpha beta", args)
        self.assertIn("dry_run=true", args)
        self.assertIn("(dry run)", summary)
        self.assertIn("nothing was uploaded", summary)

    def test_book_status_failure_and_refused_start_mark_every_book(self):
        self.write("fail.txt", "alpha beta gamma\n")
        result, rows, _ = self.run_sweep(STEP="book-status", DRY_RUN="false")
        self.assertEqual(result.returncode, 1)
        self.assertEqual({v[0] for v in rows.values()}, {"failure"})
        self.write("fail.txt", "")
        self.write("started.log", "")
        self.write("nostart.txt", "alpha beta gamma\n")
        result, rows, _ = self.run_sweep(STEP="book-status")
        self.assertEqual(result.returncode, 1)
        self.assertEqual({v[0] for v in rows.values()}, {"not started"})

    def test_plain_media_is_no_longer_a_step(self):
        result, _, _ = self.run_sweep(STEP="plain-media")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.started(), [])

    def test_update_book_step_sends_only_the_repo(self):
        self.run_sweep(DRY_RUN="false")
        args = (self.fake / "args.log").read_text()
        self.assertIn("repo=", args)
        self.assertNotIn("topics=", args)

    def test_an_unknown_step_is_an_error(self):
        result, _, _ = self.run_sweep(STEP="nope")
        self.assertEqual(result.returncode, 1)

    def test_only_restricts_the_books(self):
        result, rows, _ = self.run_sweep(ONLY="me/beta, alpha")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(sorted(rows), ["alpha", "beta"])
        self.assertEqual(sorted(self.started()), ["alpha", "beta"])

    def test_only_with_a_stranger_is_an_error(self):
        result, _, _ = self.run_sweep(ONLY="nope")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Not books with the topic(s) habit social", result.stdout)
        self.assertEqual(self.started(), [])

    def test_no_books_is_an_error(self):
        self.write("books.txt", "")
        result, _, _ = self.run_sweep()
        self.assertEqual(result.returncode, 1)
        self.assertIn("No book repo", result.stdout)

    def test_bad_inputs(self):
        for extra in ({"BATCH": "0"}, {"BATCH": "x"}, {"DRY_RUN": "maybe"}, {"FORCE": "maybe"}):
            result, _, _ = self.run_sweep(**extra)
            self.assertEqual(result.returncode, 1, extra)
        self.assertEqual(self.started(), [])


if __name__ == "__main__":
    unittest.main()
