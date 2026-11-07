#!/usr/bin/env python3
"""Small pieces of the Add structure workflow, so they can be tested.

    add_structure_job.py pick-epub BOOK_DIR            print the one EPUB in references/
    add_structure_job.py next-branch YYYY-MM-DD        read `git ls-remote --heads` on stdin,
                                                       print feat/<date>/add-structure/v<n>
    add_structure_job.py online-note REPORT            say in the report that nothing was
                                                       verified online (no LLM in the action)

pick-epub looks in references/ and below it. Notes this pipeline made
(`*-notes-*.epub`, `*xray-notes*`) are ignored. Zero or several EPUBs: exit 1
with a message that lists what was found.
"""

import re
import sys
from pathlib import Path

ONLINE_NOTE = (
    "_Not run: this report was made by the Add structure action, which has no "
    "language model and no web access. The internal checks above are all that "
    "was verified. For a known book, run the add-structure skill on this repo "
    "to compare the headings with the publisher's and author's pages._\n")


def is_own_notes(name):
    low = name.lower()
    return "xray-notes" in low or "-notes-" in low


def pick_epub(book_dir):
    folder = Path(book_dir) / "references"
    if not folder.is_dir():
        raise SystemExit("The repo has no references/ folder.")
    found = sorted(p for p in folder.rglob("*")
                   if p.is_file() and p.suffix.lower() == ".epub"
                   and not is_own_notes(p.name))
    if not found:
        raise SystemExit("No EPUB found in references/. Add the book's EPUB "
                         "(other formats are not handled by this action).")
    if len(found) > 1:
        raise SystemExit("More than one EPUB in references/ (%s). Keep one "
                         "or run the add-structure skill, which can ask."
                         % ", ".join(str(p.relative_to(folder)) for p in found))
    return found[0]


def next_branch(date, ls_remote_text):
    """v<n> is the highest existing v across all dates, plus one."""
    highest = 0
    for line in ls_remote_text.splitlines():
        m = re.search(r"refs/heads/feat/[^/]+/add-structure/v(\d+)\s*$", line)
        if m:
            highest = max(highest, int(m.group(1)))
    return "feat/%s/add-structure/v%d" % (date, highest + 1)


def online_note(report_path):
    path = Path(report_path)
    text = path.read_text(encoding="utf8")
    if "_Not run yet._" in text:
        text = text.replace("_Not run yet._\n", ONLINE_NOTE).replace(
            "_Not run yet._", ONLINE_NOTE.strip())
    elif "## Online verification" not in text:
        text += "\n## Online verification\n\n" + ONLINE_NOTE
    path.write_text(text, encoding="utf8")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("pick-epub", "next-branch", "online-note"):
        print(__doc__)
        return 2
    command, arg = argv
    if command == "pick-epub":
        print(pick_epub(arg))
    elif command == "next-branch":
        print(next_branch(arg, sys.stdin.read()))
    else:
        online_note(arg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
