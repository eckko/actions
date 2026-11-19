#!/usr/bin/env python3
"""Put the plain PDF of notes.docx back where the large-print trial left a big one.

Usage:
  notes_pdf.py needed TARGET
  notes_pdf.py build  TARGET --report FILE

TARGET is a checkout of the book repo. notes.docx is only read, never changed.

The large-print PDF (every font x2.5, stamped with the document property
/LargePrintOf) did not work out. A references/notes.pdf that still carries
that stamp is replaced by the plain LibreOffice conversion of notes.docx: the
same layout as the DOCX, nothing scaled. Any other notes.pdf is left alone,
and a missing one is not made here (add-notes delivers it).

needed  prints "yes" when references/notes.docx exists and references/notes.pdf
        carries the large-print stamp, otherwise "no".
build   converts notes.docx with LibreOffice and writes references/notes.pdf
        (no stamp), so a later run finds nothing to do. Exit 1, and the
        existing notes.pdf stays as it was, when the conversion fails.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KEY = "/LargePrintOf"


def stamp_in(pdf):
    """The large-print stamp in a PDF, or "" when it has none or cannot be read."""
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
    return docx.is_file() and pdf.is_file() and bool(stamp_in(pdf))


def convert(docx, out_dir):
    """The LibreOffice PDF of a DOCX in out_dir; (path or None, problem or "")."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None, "LibreOffice (soffice) is not installed"
    # a private profile folder: a stuck default profile cannot block the run
    profile = Path(out_dir) / "profile"
    run = subprocess.run(
        [soffice, "-env:UserInstallation=file://%s" % profile, "--headless",
         "--convert-to", "pdf", "--outdir", str(out_dir), str(docx)],
        capture_output=True, text=True, timeout=600)
    out = Path(out_dir) / (Path(docx).stem + ".pdf")
    if run.returncode != 0 or not out.is_file():
        return None, "LibreOffice could not convert notes.docx: %s" % (
            (run.stderr or run.stdout).strip()[:200])
    return out, ""


def build(target, report):
    docx, pdf = paths(target)
    if not needed(target):
        line = ("- `references/notes.pdf`: not the large-print PDF (or no "
                "`notes.docx`), left as it is")
        Path(report).write_text(line + "\n", encoding="utf8")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        out, problem = convert(docx, tmp)
        if out is None:
            Path(report).write_text(
                "- `references/notes.pdf`: NOT rebuilt\n  - %s\n" % problem,
                encoding="utf8")
            return 1
        pdf.write_bytes(out.read_bytes())
    Path(report).write_text(
        "- `references/notes.pdf`: replaced the large-print PDF with the plain "
        "PDF of `notes.docx` (same layout as the DOCX)\n", encoding="utf8")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("needed")
    n.add_argument("target")
    b = sub.add_parser("build")
    b.add_argument("target")
    b.add_argument("--report", required=True)
    args = parser.parse_args(argv)
    if args.cmd == "needed":
        print("yes" if needed(args.target) else "no")
        return 0
    return build(args.target, args.report)


if __name__ == "__main__":
    sys.exit(main())
