#!/usr/bin/env python3
"""Deep check of one book repo: opens the real book, notes and questions files.

  deep_verify.py run REPO_DIR SKILLS_DIR WORK_DIR --out report.json [--repo NAME]
      REPO_DIR    a checkout of the book repo (with its files, not just git data)
      SKILLS_DIR  a checkout of claude-memory's skills/ folder (its checkers are run)
      WORK_DIR    scratch folder
      Writes {"v": 1, "repo", "at", "sha", "verdict", "sections": {...}}.
      Sections (each {"verdict": PASS|FAIL|SKIPPED, "problems": [...],
      "warnings": [...], "info": {...}}):
        book       add-notes check_structure_vs_book.py: structure.json against
                   the real EPUB/PDF/DOCX (sha256, every title in book order,
                   sampled word counts, verification report verdict)
        verified   user-verified-structure.md against structure.json (both ways)
        notes      each of notes.docx / .epub / .pdf opened: every part, chapter
                   and appendix title present, in structure order, with text under
                   it; the three formats agree; notes:book word ratio
        questions  add-questions check_questions_contract.py, plus: the bank
                   points at this structure (sha256), every chapter has items,
                   every item's node exists
      verdict: FAIL when any section FAILs, PASS when none fails and book passed.

  deep_verify.py upload report.json
      Puts it in the library's R2 bucket at admin/verify/<repo>.json (R2_*).

The report holds counts, numbers, titles of structure nodes and file names. It
never holds book text (titles of chapters are already in the Worker's cards).
"""

import argparse
import html
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import book_artifacts as art  # noqa: E402

NORM = art.norm
UNIT_ROLES = art.UNIT_ROLES
MAX_PROBLEMS = 30


def section(verdict, problems=(), warnings=(), info=None):
    return {"verdict": verdict, "problems": list(problems)[:MAX_PROBLEMS],
            "warnings": list(warnings)[:MAX_PROBLEMS], "info": info or {}}


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------- notes files

def strip_tags(raw):
    return html.unescape(re.sub(r"<[^>]+>", " ", raw))


def docx_blocks(data):
    """[(heading text or None, words)] in order: headings with the words under them."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode("utf8", "replace")
    out = []
    for para in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        text = " ".join(strip_tags(para).split())
        if not text:
            continue
        style = re.search(r'<w:pStyle w:val="([^"]+)"', para)
        heading = bool(style and re.match(r"(?i)heading\s*\d|title", style.group(1)))
        out.append((text, heading))
    return fold(out)


def epub_blocks(data):
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(n for n in z.namelist()
                       if n.lower().endswith((".xhtml", ".html", ".htm")))
        for name in names:
            raw = z.read(name).decode("utf8", "replace")
            for m in re.finditer(r"<(h[1-6]|p|li)[ >].*?</\1>", raw, flags=re.S | re.I):
                text = " ".join(strip_tags(m.group(0)).split())
                if text:
                    out.append((text, m.group(1).lower().startswith("h")))
    return fold(out)


def pdf_blocks(data):
    """PDF: no styles, so bookmarks give the headings and the page text the words."""
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    marks = []

    def walk(items):
        for item in items:
            if isinstance(item, list):
                walk(item)
            else:
                title = " ".join((getattr(item, "title", "") or "").split())
                if title:
                    marks.append(title)
    try:
        walk(reader.outline)
    except Exception:
        marks = []
    text = " ".join((page.extract_text() or "") for page in reader.pages)
    return marks, len(text.split()), text


def fold(items):
    """items: [(text, is_heading)] -> [{"title", "words"}] (words until next heading)."""
    blocks, current = [], None
    for text, heading in items:
        if heading:
            current = {"title": text, "words": 0}
            blocks.append(current)
        elif current is not None:
            current["words"] += len(text.split())
    return blocks


def in_order(units, titles, text=None):
    """(missing, out_of_order): units whose title is not among titles (or in text)."""
    keys = [NORM(t) for t in titles]
    missing, wrong, at = [], [], 0
    for number, title in units:
        key = NORM(title)
        try:
            found = keys.index(key, at)
            at = found + 1
        except ValueError:
            if key in keys:
                wrong.append(number)
            elif text is not None and key in text:
                continue
            else:
                missing.append(number)
    return missing, wrong


def check_notes(repo, structure, book_words):
    units = [(n["number"], n["title"]) for n in structure["nodes"]
             if n.get("role") in UNIT_ROLES]
    problems, warnings, info, found = [], [], {"units": len(units)}, {}
    for ext in ("docx", "epub", "pdf"):
        path = repo / "references" / ("notes." + ext)
        if not path.is_file():
            problems.append("notes.%s is missing" % ext)
            continue
        data = path.read_bytes()
        try:
            if ext == "pdf":
                marks, words, text = pdf_blocks(data)
                missing, wrong = in_order(units, marks, NORM(text))
                empty = []
            else:
                blocks = (docx_blocks if ext == "docx" else epub_blocks)(data)
                titles = [b["title"] for b in blocks]
                words = sum(b["words"] for b in blocks)
                missing, wrong = in_order(units, titles)
                by_key = {NORM(b["title"]): b["words"] for b in blocks}
                empty = [n for n, t in units if by_key.get(NORM(t), 1) == 0]
        except Exception as problem:                  # unreadable file
            problems.append("notes.%s cannot be opened: %s" % (ext, str(problem)[:80]))
            continue
        found[ext] = {"missing": missing, "words": words}
        info["notes." + ext] = {"words": words, "titlesMissing": len(missing),
                                "outOfOrder": len(wrong), "emptyUnits": len(empty)}
        if missing:
            problems.append("notes.%s: %d of %d chapters not found (%s)" % (
                ext, len(missing), len(units), art.short(missing)))
        if wrong:
            problems.append("notes.%s: chapters out of structure order (%s)" % (
                ext, art.short(wrong)))
        if empty:
            problems.append("notes.%s: chapters with no text under them (%s)" % (
                ext, art.short(empty)))
    sizes = [v["words"] for v in found.values() if v["words"]]
    if len(sizes) > 1 and max(sizes) > 1.5 * min(sizes):
        warnings.append("the notes formats differ a lot in size (%s words)" %
                        ", ".join("%s %d" % (k, v["words"]) for k, v in found.items()))
    if sizes and book_words:
        info["ratio"] = round(max(sizes) / book_words, 3)
        if info["ratio"] > 1:
            warnings.append("notes are longer than the book (ratio %.2f)" % info["ratio"])
    return section("FAIL" if problems else "PASS", problems, warnings, info)


# ---------------------------------------------------------------- sections

def check_verified(repo, structure):
    path = repo / art.VERIFIED
    if not path.is_file():
        return section("SKIPPED", warnings=["user-verified-structure.md is missing"])
    text = path.read_text(encoding="utf8", errors="replace")
    lines = art.lines_of(text)
    nodes = art.toc_nodes(text) if len(lines) >= art.MIN_LINES else []
    if not nodes:
        return section("SKIPPED", warnings=["user-verified-structure.md has no readable TOC yet"])
    verified = {(NORM(n), NORM(t)) for n, t in nodes}
    extracted = {(NORM(n["number"]), NORM(n["title"])) for n in structure["nodes"]}
    only_ver = sorted(verified - extracted)
    only_ext = sorted(extracted - verified)
    problems = []
    if only_ver:
        problems.append("%d verified lines are not in structure.json (%s)" % (
            len(only_ver), art.short(n for n, _ in only_ver)))
    if only_ext:
        problems.append("%d structure.json nodes are not in the verified file (%s)" % (
            len(only_ext), art.short(n for n, _ in only_ext)))
    flag = re.search(r"(?im)^\s*verified\s*:\s*(true|false)", text)
    info = {"verifiedLines": len(verified), "nodes": len(extracted),
            "flag": flag.group(1).lower() if flag else None}
    return section("FAIL" if problems else "PASS", problems, info=info)


def check_questions(repo, skills, structure):
    path = repo / "questions.json"
    if not path.is_file():
        return section("FAIL", ["questions.json not found"])
    bank = load_json(path)
    if not isinstance(bank, dict):
        return section("FAIL", ["questions.json is not valid JSON"])
    structure_path = repo / art.STRUCTURE
    out = subprocess.run(
        [sys.executable, "-I", str(skills / "add-questions/tools/check_questions_contract.py"),
         str(path), str(structure_path), "--media-dir", str(repo / "media")],
        capture_output=True, text=True, cwd=str(skills / "add-questions/tools"))
    problems = [ln.strip(" -") for ln in out.stdout.splitlines()
                if ln.strip().lower().startswith(("error", "- error", "stop"))]
    if out.returncode != 0 and not problems:
        problems = [ln.strip() for ln in (out.stdout + out.stderr).splitlines() if ln.strip()][:10]
    warnings = [ln.strip(" -") for ln in out.stdout.splitlines()
                if ln.strip().lower().startswith(("warning", "- warning"))]
    numbers = {n["number"] for n in structure["nodes"]}
    items = list(bank.get("questions", [])) + list(bank.get("concepts", []))
    stray = sorted({str(i.get("node")) for i in items
                    if i.get("node") is not None and str(i.get("node")) not in numbers})
    if stray:
        problems.append("items point at nodes that do not exist (%s)" % art.short(stray))
    covered = {str(i.get("node")) for i in items}
    excluded = set(map(str, bank.get("excludedNodes", []) or []))
    chapters = [n for n in structure["nodes"] if n.get("role") == "chapter"
                and n.get("words", 0) > art.QUESTION_MIN_WORDS and n["number"] not in excluded]
    bare = [n["number"] for n in chapters if n["number"] not in covered]
    if bare:
        problems.append("%d chapters have no questions (%s)" % (len(bare), art.short(bare)))
    info = {"questions": len(bank.get("questions", [])), "concepts": len(bank.get("concepts", [])),
            "chaptersWithoutItems": len(bare)}
    return section("FAIL" if problems else "PASS", problems, warnings, info)


def check_book(repo, skills, work):
    out_json = Path(work) / "book-check.json"
    out = subprocess.run(
        [sys.executable, "-I", str(skills / "add-notes/tools/check_structure_vs_book.py"),
         str(repo), str(work), "--json", str(out_json)],
        capture_output=True, text=True, cwd=str(skills / "add-notes/tools"))
    result = load_json(out_json)
    if result is None:
        tail = [ln for ln in (out.stdout + out.stderr).splitlines() if ln.strip()][-5:]
        return section("FAIL", ["the book could not be checked: " + " | ".join(tail)[:300]])
    info = {k: result[k] for k in ("headings", "schemaVersion", "verdict") if k in result}
    info["samples"] = result.get("samples", [])
    return section("PASS" if result.get("ok") else "FAIL",
                   result.get("problems", []), result.get("warnings", []), info)


def run(repo, skills, work, name=""):
    repo, skills = Path(repo).resolve(), Path(skills).resolve()
    Path(work).mkdir(parents=True, exist_ok=True)
    structure = load_json(repo / art.STRUCTURE)
    sections = {}
    if not (isinstance(structure, dict) and isinstance(structure.get("nodes"), list)):
        sections["book"] = section("FAIL", ["book-structure/structure.json is missing or unreadable"])
        for key in ("verified", "notes", "questions"):
            sections[key] = section("SKIPPED", warnings=["needs structure.json"])
    else:
        sections["book"] = check_book(repo, skills, work)
        sections["verified"] = check_verified(repo, structure)
        book_words = structure.get("wordsTotal") or sum(
            n.get("words", 0) for n in structure["nodes"] if n.get("depth") == 1)
        sections["notes"] = check_notes(repo, structure, book_words)
        sections["questions"] = check_questions(repo, skills, structure)
    failed = [k for k, v in sections.items() if v["verdict"] == "FAIL"]
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                         capture_output=True, text=True).stdout.strip()
    return {"v": 1, "repo": name or repo.name,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sha": sha, "verdict": "FAIL" if failed else "PASS",
            "failed": failed, "sections": sections}


def upload(path):
    sys.path.insert(0, str(HERE))
    import publish_r2
    report = json.loads(Path(path).read_text(encoding="utf8"))
    client = publish_r2.make_client()
    client.put_object(Bucket=os.environ["R2_BUCKET"],
                      Key="admin/verify/%s.json" % report["repo"],
                      Body=json.dumps(report, indent=1).encode(),
                      ContentType="application/json")


def summary(report):
    lines = ["| Section | Verdict | Problems |", "|---|---|---|"]
    for key, sec in report["sections"].items():
        lines.append("| %s | %s | %d |" % (key, sec["verdict"], len(sec["problems"])))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("repo")
    p.add_argument("skills")
    p.add_argument("work")
    p.add_argument("--out", required=True)
    p.add_argument("--repo-name", default="")
    u = sub.add_parser("upload")
    u.add_argument("file")
    s = sub.add_parser("summary")
    s.add_argument("file")
    args = parser.parse_args(argv)
    if args.cmd == "run":
        report = run(args.repo, args.skills, args.work, args.repo_name)
        Path(args.out).write_text(json.dumps(report, indent=1, ensure_ascii=False))
        print(summary(report))
        return 0
    if args.cmd == "upload":
        upload(args.file)
        return 0
    print(summary(json.loads(Path(args.file).read_text())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
