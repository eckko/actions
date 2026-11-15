#!/usr/bin/env python3
"""Keep references/notes.pdf of a book repo the large-print PDF of notes.docx.

Usage:
  notes_pdf.py needed TARGET
  notes_pdf.py build  TARGET LARGE_PDF.py --report FILE

TARGET is a checkout of the book repo. notes.docx is only read, never changed.

needed  prints "yes" when references/notes.docx exists and references/notes.pdf
        is not yet the large-print PDF of it, otherwise "no" (nothing to do:
        no notes.docx, or the PDF already carries this DOCX's stamp).
build   runs LARGE_PDF.py (skills/add-notes/tools/large_pdf.py of claude-memory:
        every font size x2.5, bookmarks, Contents numbers fixed) on notes.docx
        and writes references/notes.pdf. The PDF is stamped (document
        property /LargePrintOf) with the DOCX's sha256 and the factor, which is
        how a later run knows it is up to date and leaves it alone: running
        update-book twice does not open a second pull request. Exit 1, and the
        existing notes.pdf stays as it was, when the build reports a problem.
"""

import argparse
import hashlib
import importlib.util
import sys
import tempfile
from pathlib import Path

FACTOR = 2.5  # the stamp also says "flat nofoot": single-sided, no mirrored margins, no title in the footer
KEY = "/LargePrintOf"


def stamp_of(docx):
    digest = hashlib.sha256(Path(docx).read_bytes()).hexdigest()
    return "sha256:%s factor:%g flat nofoot" % (digest, FACTOR)


def stamp_in(pdf):
    """The stamp in a PDF, or "" when it has none or cannot be read."""
    try:
        from pypdf import PdfReader
        return str((PdfReader(str(pdf)).metadata or {}).get(KEY, ""))
    except Exception:  # unreadable PDF: treated as not stamped
        return ""


def paths(target):
    folder = Path(target) / "references"
    return folder / "notes.docx", folder / "notes.pdf"


def needed(target):
    docx, pdf = paths(target)
    if not docx.is_file():
        return False
    return not (pdf.is_file() and stamp_in(pdf) == stamp_of(docx))


def load(script):
    spec = importlib.util.spec_from_file_location("large_pdf", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stamp(pdf, value):
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(str(pdf)))
    writer.add_metadata({KEY: value})
    with open(pdf, "wb") as out:
        writer.write(out)


def build(target, script, report):
    docx, pdf = paths(target)
    if not docx.is_file():
        line = "- `references/notes.pdf`: no `notes.docx`, left as it is"
        Path(report).write_text(line + "\n", encoding="utf8")
        return 0
    if not needed(target):
        line = ("- `references/notes.pdf`: already the large-print PDF of "
                "this `notes.docx`")
        Path(report).write_text(line + "\n", encoding="utf8")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "notes.pdf"
        problems = load(script).build(docx, out, FACTOR)
        if problems or not out.is_file():
            lines = ["- `references/notes.pdf`: NOT rebuilt"]
            lines += ["  - " + p for p in problems]
            Path(report).write_text("\n".join(lines) + "\n", encoding="utf8")
            return 1
        stamp(out, stamp_of(docx))
        verb = "replaced" if pdf.is_file() else "added"
        pdf.write_bytes(out.read_bytes())
    line = ("- `references/notes.pdf`: %s, large print (fonts x%g, bookmarks, "
            "Contents with links), built from `notes.docx`" % (verb, FACTOR))
    Path(report).write_text(line + "\n", encoding="utf8")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("needed")
    n.add_argument("target")
    b = sub.add_parser("build")
    b.add_argument("target")
    b.add_argument("script")
    b.add_argument("--report", required=True)
    args = parser.parse_args(argv)
    if args.cmd == "needed":
        print("yes" if needed(args.target) else "no")
        return 0
    return build(args.target, args.script, args.report)


if __name__ == "__main__":
    sys.exit(main())
