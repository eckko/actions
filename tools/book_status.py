#!/usr/bin/env python3
"""Automatic checks for the admin book status page.

The Check books workflow gives this script what git already knows about a
book repo (file paths and their blob ids, which change whenever a file's
content changes), so no book file has to be downloaded.

  book_status.py collect --tree TREE_FILE [--questions FILE] [--repo NAME]
      TREE_FILE is the output of: git ls-tree -r HEAD -- references book-structure questions.json
      Prints the "auto" facts of one book as JSON.

  book_status.py merge --out FILE REPO=AUTO_JSON_FILE ...
      Collects several books into one JSON object keyed by repo name.

Conventions (see README.md, "Book status checks"):
  references/   book files are .epub .pdf .docx whose name has no "notes";
                notes files are the same formats whose name has "notes".
  book-structure/  any files; the whole folder is hashed.
  questions.json   the quiz; it counts as built only with at least one concept.
                   The template's sample (id "sample-book" / "Sample Book") and
                   an empty one ("concepts": []) are "no quiz".
"""

import argparse
import hashlib
import json
import re
import sys

FORMATS = ("epub", "pdf", "docx")
BOOK_REQUIRED = ("epub", "pdf")      # docx is optional for the book itself
NOTES_REQUIRED = ("epub", "pdf", "docx")
SAMPLE_QUIZ_ID = "sample-book"
SAMPLE_QUIZ_BOOK = "Sample Book"


def parse_tree(text):
    """Return {path: blob_id} from `git ls-tree -r` lines."""
    files = {}
    for line in text.splitlines():
        match = re.match(r"^\d+ blob ([0-9a-f]+)\t(.+)$", line.strip("\n"))
        if match:
            files[match.group(2)] = match.group(1)
    return files


def short(blob_id):
    return blob_id[:12] if blob_id else None


def formats_in(files, notes):
    """Per format: whether a file is present, its short hash and its name."""
    found = {fmt: {"present": False, "hash": None, "name": None}
             for fmt in FORMATS}
    for path in sorted(files):
        if not path.startswith("references/"):
            continue
        name = path.split("/")[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in FORMATS:
            continue
        if bool(re.search("notes", name, re.I)) != notes:
            continue
        if not found[ext]["present"]:      # the first file by name wins
            found[ext] = {"present": True, "hash": short(files[path]),
                          "name": name}
    return found


def folder_hash(files, prefix):
    parts = ["%s:%s" % (p, files[p]) for p in sorted(files)
             if p.startswith(prefix)]
    if not parts:
        return None, 0
    digest = hashlib.sha256("\n".join(parts).encode()).hexdigest()
    return digest[:12], len(parts)


def quiz_facts(files, questions_text):
    """The quiz counts as built only when questions.json holds real concepts.

    Not built: no file, the template's sample, or a file with no concepts
    (for example {"concepts": [], "questions": []}). A file that exists but
    cannot be read is an error, never a guess.
    """
    blob = files.get("questions.json")
    none = {"present": False, "hash": None, "units": 0}
    if not blob:
        return none
    try:
        data = json.loads(questions_text or "")
    except ValueError:
        raise ValueError("questions.json exists but could not be read")
    if not isinstance(data, dict):
        return none
    if data.get("id") == SAMPLE_QUIZ_ID or data.get("book") == SAMPLE_QUIZ_BOOK:
        return none
    concepts = [c for c in (data.get("concepts") or []) if isinstance(c, dict)]
    if not concepts:
        return none
    units = len({c.get("unit") for c in concepts})
    return {"present": True, "hash": short(blob), "units": units}


def reasons(stage, facts, required):
    out = []
    for fmt in required:
        if not facts["formats"][fmt]["present"]:
            out.append({"code": "missing_file", "stage": stage, "format": fmt})
    return out


def collect(tree_text, questions_text=None):
    files = parse_tree(tree_text)
    book = {"formats": formats_in(files, notes=False)}
    notes = {"formats": formats_in(files, notes=True)}
    structure_hash, structure_files = folder_hash(files, "book-structure/")
    structure = {"present": structure_files > 0, "hash": structure_hash,
                 "files": structure_files}
    quiz = quiz_facts(files, questions_text)
    problems = (reasons("files", book, BOOK_REQUIRED) +
                reasons("notes", notes, NOTES_REQUIRED))
    if not structure["present"]:
        problems.append({"code": "missing_file", "stage": "structure"})
    if not quiz["present"]:
        problems.append({"code": "missing_file", "stage": "quiz"})
    return {
        "files": book, "structure": structure, "notes": notes, "quiz": quiz,
        "required": {"files": list(BOOK_REQUIRED),
                    "notes": list(NOTES_REQUIRED)},
        "reasons": problems,
    }


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("collect")
    one.add_argument("--tree", required=True)
    one.add_argument("--questions")
    merge = sub.add_parser("merge")
    merge.add_argument("--out", required=True)
    merge.add_argument("pairs", nargs="*")
    args = parser.parse_args(argv)

    if args.command == "collect":
        with open(args.tree, encoding="utf-8") as handle:
            tree = handle.read()
        questions = None
        if args.questions:
            try:
                with open(args.questions, encoding="utf-8") as handle:
                    questions = handle.read()
            except OSError:
                questions = None
        try:
            facts = collect(tree, questions)
        except ValueError as problem:
            sys.stderr.write("%s\n" % problem)
            return 1
        json.dump(facts, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    merged = {}
    for pair in args.pairs:
        repo, _, path = pair.partition("=")
        with open(path, encoding="utf-8") as handle:
            merged[repo] = json.load(handle)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(merged, handle, indent=2, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
