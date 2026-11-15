#!/usr/bin/env python3
"""Small pieces of the Refresh library workflow, so they can be tested.

    refresh_job.py pick-files BOOK_DIR   print epub=, notes=, pdf=, buildable=
    refresh_job.py tags                  read a topics JSON list on stdin,
                                         print the subject tags, comma-joined
    refresh_job.py parse-books TEXT      print one valid repo name per line,
                                         or the word changed or all

A book repo holds data only, so what to build is found by convention (the
same one the Check books workflow uses): in references/, the notes file is
an .epub whose name has "notes", the book is the one other .epub. A book
with no .epub is buildable when questions.json has questions. A book with an
.epub and nothing else is buildable: the build takes its title, author and
chapters from the EPUB, and the app turns Notes and Test off. One whose
questions.json has only an id and a title (no questions yet) is built too,
as a listing with Read and Test off, so every book can be seen in the app. So
is one whose only content is book-structure/book.json with a title (a book
just made by Create book, which may have just a cover).

The PDF view is a flag of the build (--pdf): it is passed when references/
holds a file named book.pdf, in any letter case (Book.PDF counts). Any other
PDF there, such as a notes PDF, is never picked. A PDF alone does not make a
book buildable: the build takes the title from the EPUB, questions.json or
book-structure/book.json.
"""

import json
import re
import sys
from pathlib import Path

NAME = re.compile(r"^[A-Za-z0-9._-]+$")
WORDS = ("changed", "all")


def pick_files(book_dir):
    """The book EPUB and the notes EPUB of a book repo checkout.

    @param book_dir: the checkout folder
    @return: (epub path or "", notes path or "", buildable) with paths
        relative to the checkout
    @raise SystemExit: more than one book EPUB or more than one notes EPUB
    """
    root = Path(book_dir)
    folder = root / "references"
    books, notes = [], []
    if folder.is_dir():
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix.lower() != ".epub":
                continue
            if "originals" in path.relative_to(folder).parts[:-1]:
                continue
            kind = notes if "notes" in path.name.lower() else books
            kind.append(path.relative_to(root).as_posix())
    for label, found in (("book", books), ("notes", notes)):
        if len(found) > 1:
            raise SystemExit("More than one %s EPUB in references/ (%s)."
                             % (label, ", ".join(found)))
    epub = books[0] if books else ""
    return (epub, notes[0] if notes else "",
            bool(epub) or has_quiz(root) or has_listing(root))


def pick_named_pdf(book_dir, wanted):
    """references/<wanted>, whatever its letter case.

    @param book_dir: the checkout folder
    @param wanted: the lower-case file name ("book.pdf" or "notes.pdf")
    @return: its path relative to the checkout, or "" when there is none
    @raise SystemExit: two files that differ only in letter case
    """
    root = Path(book_dir)
    folder = root / "references"
    found = []
    if folder.is_dir():
        found = [path.relative_to(root).as_posix()
                 for path in sorted(folder.iterdir())
                 if path.is_file() and path.name.lower() == wanted]
    if len(found) > 1:
        raise SystemExit("More than one %s in references/ (%s)."
                         % (wanted, ", ".join(found)))
    return found[0] if found else ""


def pick_pdf(book_dir):
    """The book's PDF: references/book.pdf, whatever its letter case.

    @param book_dir: the checkout folder
    @return: its path relative to the checkout, or "" when there is none
    @raise SystemExit: two files that differ only in letter case
    """
    return pick_named_pdf(book_dir, "book.pdf")


def pick_notes_pdf(book_dir):
    """The notes PDF: references/notes.pdf, whatever its letter case.

    @param book_dir: the checkout folder
    @return: its path relative to the checkout, or "" when there is none
    @raise SystemExit: two files that differ only in letter case
    """
    return pick_named_pdf(book_dir, "notes.pdf")


def has_listing(root):
    """True when the book can be listed with a title alone.

    That is a questions.json that names a book (an id) even with no
    questions, or a book-structure/book.json with a title (what Create book
    writes: a new book has no file yet but is still listed, with its cover).
    """
    for name, key in (("questions.json", "id"),
                      ("book-structure/book.json", "title")):
        try:
            data = json.loads((Path(root) / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and str(data.get(key) or "").strip():
            return True
    return False


def has_quiz(root):
    """True when questions.json holds at least one question."""
    path = Path(root) / "questions.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise SystemExit("questions.json exists but could not be read")
    return bool(isinstance(data, dict) and data.get("questions"))


def subject_tags(topics):
    """The tags of a book: its topics except "book".

    @param topics: list of topic names from the GitHub API
    @return: list, in the given order
    """
    return [t for t in topics if t and t != "book"]


def parse_books(text):
    """The books a run was asked for.

    @param text: repo names separated by spaces, commas or newlines, or
        "changed" / "all" (every book repo)
    @return: ["changed"] or ["all"] for those words, else the names,
        without duplicates, in order
    @raise SystemExit: an invalid name or nothing at all
    """
    words = [w for w in re.split(r"[\s,]+", text.strip()) if w]
    if not words:
        raise SystemExit("Name the books to refresh, or use changed.")
    if len(words) == 1 and words[0].lower() in WORDS:
        return [words[0].lower()]
    seen = []
    for name in words:
        if not NAME.match(name):
            raise SystemExit("'%s' is not a repo name." % name)
        if name not in seen:
            seen.append(name)
    return seen


def main(argv=None):
    """Command line entry."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["pick-files"] and len(argv) == 2:
        epub, notes, buildable = pick_files(argv[1])
        print("epub=%s\nnotes=%s\npdf=%s\nnotespdf=%s\nbuildable=%s"
              % (epub, notes, pick_pdf(argv[1]), pick_notes_pdf(argv[1]),
                 "true" if buildable else "false"))
    elif argv[:1] == ["tags"] and len(argv) == 1:
        print(",".join(subject_tags(json.loads(sys.stdin.read() or "[]"))))
    elif argv[:1] == ["parse-books"] and len(argv) == 2:
        print("\n".join(parse_books(argv[1])))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
