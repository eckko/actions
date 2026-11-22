#!/usr/bin/env python3
"""Bring a checked-out book repo to the standard layout, and check it.

Usage:
  book_repo.py tidy  TARGET BUNDLE --report FILE
  book_repo.py check TARGET --report FILE [--json FILE]

TARGET is a checkout of the book repo, BUNDLE the folder holding the files
every book repo gets (book-repo/ in this repo: .github/workflows/*.yml).

tidy changes TARGET in place (the caller decides whether to push it):
  - only the whitelisted top-level paths stay (WHITELIST below); anything else
    is deleted, but EPUB/PDF/DOCX files found in it are first moved to
    references-other/
  - .github keeps only the bundled release workflow, copied
    from BUNDLE
  - root book.json goes to book-structure/book.json, question.json becomes
    questions.json, README.md is rewritten as ReadMe.md
  - references/ keeps one book.epub|pdf|docx and one notes.epub|pdf|docx;
    every other file moves to references-other/
  - structure.json's source.file follows the book's new name (nothing else in
    that file is touched)
  - book-structure/user-reports/user-verified-{structure,notes,questions,book,shorts}.md
    are created empty when missing (an old empty .yml is removed, a filled
    one is renamed to .md)
  - ReadMe.md is rebuilt: title, Status, Content structure, Metadata

check reads TARGET and writes a checklist. Exit 1 when a check FAILED. A check
that waits for the user's sign-off never fails the run.

A user-verified-*.md file means: empty or missing = not verified;
a line "verified: true" = verified; "verified: false" = rejected (write
whatever notes you like around it; the line may be bold or in a list or in
front matter). An optional "Nodes" line (or heading) followed by list items
"- 1.2 Title" or table rows "| 1.2 | Title |" is compared with structure.json.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

WHITELIST = {
    ".github", "images", "book-structure", "media", "references",
    "references-other", ".gitignore", "questions.json", "shorts.json",
    "ReadMe.md",
}
BOOK_EXTS = (".epub", ".pdf", ".docx")
WORKFLOWS = ("release.yml",)
REPORT_FILES = {
    "structure": "user-verified-structure.md",
    "notes": "user-verified-notes.md",
    "questions": "user-verified-questions.md",
    "book": "user-verified-book.md",
    "shorts": "user-verified-shorts.md",
}
OTHER = "references-other"
ROLES = {"front", "closing", "back", "part", "chapter", "appendix", "section"}
NODE_KEYS = ("order", "number", "depth", "level", "title", "role", "parent",
             "source", "words", "wordsTotal", "children")

PASS, FAIL, WARN, SKIP, WAIT, REJECTED = "✅", "❌", "⚠️", "⚪", "⏳", "🚫"


# ---------------------------------------------------------------- helpers

def structure_path(target):
    """The extractor's file in a book repo: extracted-structure.json once the
    book has a TOC contract (structure.json is then the contract, a `toc`
    tree), else structure.json (older repos)."""
    bs = Path(target) / "book-structure"
    extracted = bs / "extracted-structure.json"
    return extracted if extracted.is_file() else bs / "structure.json"


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ext_of(name):
    return os.path.splitext(name)[1].lower()


def is_notes(name):
    stem = os.path.splitext(name.lower())[0]
    return re.search(r"(^|[-_. ])notes([-_. ]|$)", stem) is not None


def unique_dest(folder, name):
    dest = Path(folder) / name
    n = 2
    while dest.exists():
        stem, ext = os.path.splitext(name)
        dest = Path(folder) / ("%s-%d%s" % (stem, n, ext))
        n += 1
    return dest


def move(src, dest_folder, log, why):
    Path(dest_folder).mkdir(parents=True, exist_ok=True)
    dest = unique_dest(dest_folder, Path(src).name)
    shutil.move(str(src), str(dest))
    log.append("move `%s` -> `%s` (%s)" % (rel_of(src), rel_of(dest), why))
    return dest


_ROOT = [Path(".")]


def rel_of(path):
    try:
        return str(Path(path).relative_to(_ROOT[0]))
    except ValueError:
        return str(path)


def all_files(folder):
    found = []
    for current, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            found.append(Path(current) / name)
    return found


def prune_empty(folder):
    for current, _dirs, _files in os.walk(folder, topdown=False):
        if Path(current) != Path(folder) and not os.listdir(current):
            os.rmdir(current)


# ------------------------------------------------- user-verified-*.md files

VERIFIED_LINE = re.compile(
    r"^[\s>*_-]*verified[\s*_]*:[\s*_]*['\"]?(\w+)['\"]?[\s*_.]*(#.*|<!--.*)?$", re.I)


def report_state(target, key):
    """('missing'|'empty'|'verified'|'rejected'|'unclear', text)"""
    path = Path(target) / "book-structure" / "user-reports" / REPORT_FILES[key]
    if not path.is_file():
        return "missing", ""
    text = path.read_text(encoding="utf8", errors="replace")
    body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = [ln.strip() for ln in body.splitlines()
             if ln.strip() and ln.strip() != "---"]
    if not lines:
        return "empty", text
    for ln in lines:
        m = VERIFIED_LINE.match(ln)
        if m:
            word = m.group(1).lower()
            if word in ("true", "yes"):
                return "verified", text
            if word in ("false", "no"):
                return "rejected", text
    return "unclear", text


def verified_nodes(text):
    """[(number, title)] from the list after a 'Nodes' line, or None."""
    out, inside = [], False
    for ln in text.splitlines():
        if re.match(r"^[\s#*_]*nodes[\s*_]*:?[\s*_]*$", ln, re.I):
            inside = True
            continue
        if not inside:
            continue
        m = re.match(r"^\s*[-*+]\s+(\d+(?:\.\d+)*)\.?\s+(.+?)\s*$", ln)
        t = re.match(r"^\s*\|\s*(\d+(?:\.\d+)*)\s*\|\s*(.*?)\s*\|?\s*$", ln)
        if m or t:
            hit = m or t
            out.append((hit.group(1), hit.group(2)))
    return out or None


# ------------------------------------------------------------------ tidy

def pick(candidates, key):
    return sorted(candidates, key=key)[0]


def tidy_references(target, structure, log, warn):
    target = Path(target)
    refs = target / "references"
    other = target / OTHER
    if not refs.is_dir():
        return
    wanted = ((structure or {}).get("source") or {}).get("file", "")
    files = all_files(refs)
    groups = {}
    for path in files:
        if ext_of(path.name) in BOOK_EXTS:
            kind = "notes" if is_notes(path.name) else "book"
            groups.setdefault((kind, ext_of(path.name)[1:]), []).append(path)
        else:
            move(path, other, log, "not a book or notes file")
    for (kind, fmt), cands in sorted(groups.items()):
        std = refs / ("%s.%s" % (kind, fmt))

        def key(p, kind=kind, std=std):
            return (p != std,
                    Path(p).name != wanted if kind == "book" else False,
                    "reader" in Path(p).name.lower(),
                    -p.stat().st_size, str(p))
        chosen = pick(cands, key)
        if len(cands) > 1:
            warn.append("%d %s .%s files in references; kept `%s`, the rest "
                        "went to %s/" % (len(cands), kind, fmt,
                                         chosen.name, OTHER))
        for p in cands:
            if p != chosen:
                move(p, other, log, "extra %s copy" % kind)
        if chosen != std:
            if std.exists():  # a loser already took its place
                move(std, other, log, "extra %s copy" % kind)
            shutil.move(str(chosen), str(std))
            log.append("rename `%s` -> `%s`" % (rel_of(chosen), rel_of(std)))
    prune_empty(refs)


def update_structure_source(target, log, warn):
    target = Path(target)
    path = structure_path(target)
    structure = read_json(path)
    if not structure:
        return
    src = structure.get("source") or {}
    old = src.get("file")
    fmt = src.get("format")
    new = "book.%s" % fmt if fmt else None
    if not old or not new or old == new:
        return
    book = target / "references" / new
    if not book.is_file():
        return
    if sha256(book) != src.get("sha256"):
        warn.append("structure.json source.file left as `%s`: the sha256 of "
                    "references/%s differs, so the structure may be stale"
                    % (old, new))
        return
    text = path.read_text(encoding="utf8")
    needle = '"file": %s' % json.dumps(old, ensure_ascii=False)
    if text.count(needle) < 1:
        warn.append("structure.json source.file could not be updated to `%s`"
                    % new)
        return
    # The first "file" key inside "source" is the one that matters.
    start = text.find('"source"')
    pos = text.find(needle, start if start >= 0 else 0)
    text = text[:pos] + '"file": %s' % json.dumps(new) + text[pos + len(needle):]
    path.write_text(text, encoding="utf8")
    log.append("structure.json source.file `%s` -> `%s`" % (old, new))


def tidy_github(target, bundle, log):
    target = Path(target)
    gh = target / ".github"
    keep = {"workflows/" + n for n in WORKFLOWS}
    if gh.is_dir():
        for path in all_files(gh):
            rel = str(path.relative_to(gh)).replace(os.sep, "/")
            if rel not in keep:
                path.unlink()
                log.append("delete `.github/%s`" % rel)
        prune_empty(gh)
    for name in WORKFLOWS:
        src = Path(bundle) / ".github" / "workflows" / name
        dest = gh / "workflows" / name
        new = src.read_bytes()
        if dest.is_file() and dest.read_bytes() == new:
            continue
        verb = "update" if dest.is_file() else "add"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(new)
        log.append("%s `.github/workflows/%s`" % (verb, name))


def tidy_top_level(target, log):
    target = Path(target)
    other = target / OTHER
    for entry in sorted(target.iterdir()):
        name = entry.name
        if name == ".git" or name in WHITELIST:
            continue
        if name in ("README.md", "book.json", "question.json"):
            continue  # handled on their own
        is_dir = entry.is_dir()
        if is_dir:
            for path in all_files(entry):
                if ext_of(path.name) in BOOK_EXTS:
                    move(path, other, log, "book file found in `%s/`" % name)
            shutil.rmtree(entry)
        else:
            entry.unlink()
        log.append("delete `%s`" % (name + "/" if is_dir else name))


def tidy_renames(target, log):
    target = Path(target)
    book_json = target / "book.json"
    inside = target / "book-structure" / "book.json"
    if book_json.is_file():
        if inside.exists():
            book_json.unlink()
            log.append("delete root `book.json` (book-structure/book.json exists)")
        else:
            inside.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(book_json), str(inside))
            log.append("move `book.json` -> `book-structure/book.json`")
    old = target / "question.json"
    new = target / "questions.json"
    if old.is_file():
        if new.exists():
            old.unlink()
            log.append("delete `question.json` (questions.json exists)")
        else:
            shutil.move(str(old), str(new))
            log.append("rename `question.json` -> `questions.json`")


def tidy_user_reports(target, log):
    folder = Path(target) / "book-structure" / "user-reports"
    for name in REPORT_FILES.values():
        path = folder / name
        old = folder / (name[:-3] + ".yml")
        if old.is_file():
            if not path.exists() and old.read_text().strip():
                old.rename(path)
                log.append("rename `book-structure/user-reports/%s` -> `%s`"
                           % (old.name, name))
                continue
            if not old.read_text().strip():
                old.unlink()
                log.append("delete empty `book-structure/user-reports/%s`"
                           % old.name)
        if not path.exists():
            folder.mkdir(parents=True, exist_ok=True)
            path.write_text("")
            log.append("add empty `book-structure/user-reports/%s`" % name)


def tidy(target, bundle):
    target = Path(target)
    _ROOT[0] = target
    log, warn = [], []
    structure = read_json(structure_path(target))
    old_readme = ""
    for name in ("ReadMe.md", "README.md"):
        if (target / name).is_file():
            old_readme = (target / name).read_text(encoding="utf8")
            break
    tidy_renames(target, log)
    tidy_references(target, structure, log, warn)
    tidy_top_level(target, log)
    update_structure_source(target, log, warn)
    tidy_github(target, bundle, log)
    tidy_user_reports(target, log)
    readme = build_readme(target, old_readme)
    if (target / "README.md").is_file():
        (target / "README.md").unlink()
        log.append("delete `README.md` (replaced by ReadMe.md)")
    out = target / "ReadMe.md"
    if not out.is_file() or out.read_text(encoding="utf8") != readme:
        out.write_text(readme, encoding="utf8")
        log.append("write `ReadMe.md` (title, Status, Content structure, Metadata)")
    return log, warn


# ---------------------------------------------------------------- README

def marked_region(text):
    m = re.search(r"<!-- add-structure:begin -->\n(.*?)<!-- add-structure:end -->",
                  text, re.S)
    return m.group(1) if m else ""


def old_parts(text):
    region = marked_region(text)
    parts = {"title": "", "summary": "", "tree": "", "generated": "",
             "meta_summary": ""}
    if region:
        m = re.search(r"^# (.+)$", region, re.M)
        if m:
            parts["title"] = m.group(1).strip()
            after = region[m.end():].lstrip("\n")
            first = after.split("\n\n", 1)[0].strip()
            if first and not first.startswith(("|", "#", "✅", "```")):
                parts["summary"] = first
        m = re.search(r"^## Content structure\s*\n+(```.*?\n```)", region,
                      re.S | re.M)
        if m:
            parts["tree"] = m.group(1)
        m = re.search(r"^_Generated by add-structure.*_$", region, re.M)
        if m:
            parts["generated"] = m.group(0)
    m = re.search(r"^\*\*Summary:\*\*.*?(?=\n\n|\Z)", text, re.S | re.M)
    if m:
        parts["meta_summary"] = m.group(0).strip()
    return parts


def tree_from_structure(structure, name):
    lines = ["```", "📂 %s" % name]
    nodes = (structure or {}).get("nodes") or []
    for node in nodes:
        depth = max(1, int(node.get("depth", 1)))
        mark = "📂" if node.get("children") else "📄"
        lines.append("%s%s %s" % ("    " * (depth - 1), mark, node.get("title", "")))
    lines.append("```")
    return "\n".join(lines)


def fmt_int(n):
    return "{:,}".format(n) if isinstance(n, int) else str(n)


def meta_rows(target, book, structure):
    target = Path(target)
    meta = (structure or {}).get("metadata") or {}
    stats = (structure or {}).get("stats") or {}
    src = (structure or {}).get("source") or {}
    book = book or {}
    authors = book.get("authors") or meta.get("creators") or []
    isbns = book.get("isbns") or []
    rows = []

    def add(label, value):
        if value not in (None, "", []):
            rows.append("| %s | %s |" % (label, value))
    add("Subtitle", book.get("subtitle"))
    add("Author", ", ".join(authors))
    add("Publisher", book.get("publisher") or meta.get("publisher"))
    add("Year", book.get("year") or (meta.get("date") or "")[:4])
    add("Edition", book.get("edition"))
    add("ISBN", ", ".join(isbns))
    add("Language", book.get("language") or meta.get("language"))
    if src.get("file"):
        add("Source file", "`%s` (%s)" % (src["file"],
                                           str(src.get("format", "")).upper()))
        add("Source sha256", "`%s`" % str(src.get("sha256", ""))[:16])
    if stats:
        add("Headings", "%s, deepest level %s" % (stats.get("headings"),
                                                  stats.get("maxDepth")))
        add("Words", fmt_int(stats.get("words")))
    add("Structure schema", (structure or {}).get("schemaVersion"))
    add("Verification", book.get("verification"))
    return rows


def generated_summary(structure):
    nodes = (structure or {}).get("nodes") or []
    top = [n for n in nodes if n.get("depth") == 1]
    parts = sum(1 for n in nodes if n.get("role") == "part")
    chapters = sum(1 for n in nodes if n.get("role") == "chapter")
    apps = sum(1 for n in nodes if n.get("role") == "appendix")
    bits = []
    if parts:
        bits.append("%d parts" % parts)
    if chapters or not bits:
        bits.append("%d chapters" % chapters)
    if apps:
        bits.append("%d appendices" % apps)
    lines = ["**Summary:** %s." % ", ".join(bits)]
    front = [n["title"] for n in top if n.get("role") == "front"]
    back = [n["title"] for n in top if n.get("role") in ("back", "closing")]
    if front:
        lines.append("Front matter: %s." % "; ".join(front))
    if back:
        lines.append("Back matter: %s." % "; ".join(back))
    return "\n".join(lines)


def status_rows(target):
    target = Path(target)
    rows = []

    def row(name, exists, key):
        if not exists:
            rows.append("|%s|-| - |" % name)
            return
        state, _ = report_state(target, key) if key else ("", "")
        mark = {"verified": "✅", "rejected": "❌"}.get(state, "-")
        rows.append("|%s|Added| %s|" % (name, mark) if mark != "-"
                    else "|%s|Added| - |" % name)
    bs = target / "book-structure"
    refs = target / "references"
    row("structure.json", (bs / "structure.json").is_file(), "structure")
    row("book.json", (bs / "book.json").is_file(), "book")
    for fmt in ("epub", "pdf", "docx"):
        row("book." + fmt, (refs / ("book." + fmt)).is_file(), "book")
    for fmt in ("epub", "pdf", "docx"):
        row("notes." + fmt, (refs / ("notes." + fmt)).is_file(), "notes")
    row("questions.json", (target / "questions.json").is_file(), "questions")
    row("shorts.json", (target / "shorts.json").is_file(), "shorts")
    return rows


def verified_tree(target):
    """The ```text tree of a signed-off user-verified-structure.md, as a fenced block, or None."""
    state, text = report_state(target, "structure")
    if state != "verified":
        return None
    m = re.search(r"```[^\n]*\n(.*?)\n```", text, re.S)
    if not m or not re.search(r"[├└]", m.group(1)):
        return None
    return "```text\n" + m.group(1).rstrip() + "\n```"


def build_readme(target, old_text):
    target = Path(target)
    book = read_json(target / "book-structure" / "book.json")
    structure = read_json(structure_path(target))
    parts = old_parts(old_text)
    title = (parts["title"] or (book or {}).get("title") or
             ((structure or {}).get("metadata") or {}).get("title") or
             target.name)
    summary = parts["summary"]
    if not summary and book and book.get("synopsis"):
        summary = book["synopsis"]
        if book.get("synopsisBy") == "claude":
            summary += " _(summary written by Claude)_"
    tree = (verified_tree(target) or parts["tree"] or
            tree_from_structure(structure, target.name))
    generated = parts["generated"] or (
        "_Generated by add-structure on %s from `book-structure/structure.json`. "
        "Do not edit between the markers; run the skill again instead._"
        % datetime.date.today().isoformat())
    out = ["<!-- add-structure:begin -->", "# " + title, ""]
    if summary:
        out += [summary, ""]
    out += ["✅ verified, ❌ failed, - missing",
            "|Artifacts|Progress|User Verified|", "|---|---|---|"]
    out += status_rows(target)
    out += ["", "", "## Content structure", "", tree, "", generated,
            "<!-- add-structure:end -->", "", "---", "", "## Metadata", ""]
    rows = meta_rows(target, book, structure)
    if rows:
        out += ["| | |", "|---|---|"] + rows + [""]
    out += [parts["meta_summary"] or generated_summary(structure), ""]
    return "\n".join(out)


# ----------------------------------------------------------- the contracts

def check_structure_contract(doc):
    errors = []
    if not isinstance(doc, dict):
        return ["structure.json is not a JSON object"]
    for key in ("schema", "schemaVersion", "source", "metadata", "stats", "nodes"):
        if key not in doc:
            errors.append("missing top-level `%s`" % key)
    if errors:
        return errors
    if doc["schema"] not in ("structure", "book-structure/1"):
        errors.append("schema is %r, expected 'structure'" % doc["schema"])
    if not re.fullmatch(r"1\.\d+\.\d+", str(doc["schemaVersion"])):
        errors.append("schemaVersion %r is not 1.x.x" % doc["schemaVersion"])
    src = doc["source"]
    if not isinstance(src, dict):
        errors.append("source is not an object")
    else:
        for key in ("file", "format", "sha256", "bytes"):
            if key not in src:
                errors.append("source.%s is missing" % key)
        if src.get("format") not in (None, "epub", "docx", "pdf"):
            errors.append("source.format %r is not epub, docx or pdf" % src.get("format"))
        if "bytes" in src and not isinstance(src["bytes"], int):
            errors.append("source.bytes is not an integer")
    if not isinstance(doc["metadata"], dict):
        errors.append("metadata is not an object")
    stats = doc["stats"]
    if not isinstance(stats, dict):
        errors.append("stats is not an object")
    else:
        for key in ("headings", "byLevel", "maxDepth", "words"):
            if key not in stats:
                errors.append("stats.%s is missing" % key)
    nodes = doc["nodes"]
    if not isinstance(nodes, list) or not nodes:
        errors.append("nodes is empty or not a list")
        return errors
    numbers = set()
    for node in nodes:
        if isinstance(node, dict) and isinstance(node.get("number"), str):
            numbers.add(node["number"])
    seen = set()
    for i, node in enumerate(nodes, 1):
        where = "node %d" % i
        if not isinstance(node, dict):
            errors.append("%s is not an object" % where)
            continue
        missing = [k for k in NODE_KEYS if k not in node]
        if missing:
            errors.append("%s (%s) lacks %s" % (where, node.get("number"),
                                                ", ".join(missing)))
            continue
        where = "node %s" % node["number"]
        if node["order"] != i:
            errors.append("%s: order is %r, expected %d" % (where, node["order"], i))
        if not re.fullmatch(r"\d+(\.\d+)*", str(node["number"])):
            errors.append("%s: number is not like 3.2.1" % where)
        if node["number"] in seen:
            errors.append("%s: number appears twice" % where)
        seen.add(node["number"])
        if not isinstance(node["depth"], int) or node["depth"] < 1:
            errors.append("%s: depth must be an integer from 1" % where)
        if not isinstance(node["level"], int) or not 1 <= node["level"] <= 6:
            errors.append("%s: level must be 1..6" % where)
        if node["role"] not in ROLES:
            errors.append("%s: role %r is not one of %s" % (
                where, node["role"], ", ".join(sorted(ROLES))))
        parent = node["parent"]
        if parent is not None and parent not in numbers:
            errors.append("%s: parent %r is not a node" % (where, parent))
        for key in ("words", "wordsTotal", "children"):
            if not isinstance(node[key], int):
                errors.append("%s: %s is not an integer" % (where, key))
        if not isinstance(node["title"], str) or not node["title"].strip():
            errors.append("%s: title is empty" % where)
    return errors


def check_book_contract(doc):
    errors = []
    if not isinstance(doc, dict):
        return ["book.json is not a JSON object"]
    for key in ("schema", "schemaVersion", "title", "sources"):
        if key not in doc:
            errors.append("book.json lacks `%s`" % key)
    if doc.get("schema") not in (None, "book-details"):
        errors.append("book.json schema is %r, expected 'book-details'" % doc.get("schema"))
    if "schemaVersion" in doc and not re.fullmatch(r"1\.\d+\.\d+", str(doc["schemaVersion"])):
        errors.append("book.json schemaVersion %r is not 1.x.x" % doc["schemaVersion"])
    return errors


def check_questions_contract(bank, structure, links=None, toc=None, bank_sha=None, toc_sha=None):
    """Version 1: every item has a `node` (the extractor's number). Version 2: no item has a
    node; links/quiz.json (`links`) lists, per TOC id, the ideas and questions of that heading."""
    errors = []
    if not isinstance(bank, dict):
        return ["questions.json is not a JSON object"]
    if bank.get("contract") != "questions":
        errors.append("contract must be 'questions' (not %r)" % bank.get("contract"))
    version2 = str(bank.get("schemaVersion", "")).startswith("2.")
    if not re.fullmatch(r"[12]\.\d+\.\d+", str(bank.get("schemaVersion", ""))):
        errors.append("schemaVersion %r must be 1.x.x or 2.x.x" % bank.get("schemaVersion"))
    link = bank.get("structure") or {}
    if link.get("sha256") != structure["source"].get("sha256"):
        errors.append("structure.sha256 is not the sha256 of the structure's source book")
    numbers = {n["number"] for n in structure["nodes"]}
    per_node = {}
    if version2:
        number_of = toc_number_of_id(toc, structure)
        if number_of is None:
            return errors + ["structure.json is not the TOC contract of extracted-structure.json "
                             "(needed to read links/quiz.json)"]
        link_errors, entries = check_link_file(links, "quiz", bank_sha, toc_sha, set(number_of))
        errors += link_errors
        items = {}
        for kind in ("concepts", "questions"):
            for item in bank.get(kind, []) or []:
                if "node" in item:
                    errors.append("%s %s still has a node: links live in links/quiz.json"
                                  % (kind[:-1], item.get("id")))
                items[(kind, item.get("id"))] = item
        seen = set()
        for tid, entry in entries.items():
            for kind in ("concepts", "questions"):
                for ident in entry.get(kind, []) if isinstance(entry, dict) else []:
                    if (kind, ident) not in items:
                        errors.append("links/quiz.json lists %s %s, which the bank does not have"
                                      % (kind[:-1], ident))
                    elif (kind, ident) in seen:
                        errors.append("%s %s is linked twice" % (kind[:-1], ident))
                    seen.add((kind, ident))
                    num = number_of.get(tid)
                    if num is not None:
                        per_node[num] = per_node.get(num, 0) + 1
        for key in items:
            if key not in seen:
                errors.append("%s %s is in no link entry (about no heading of the TOC)"
                              % (key[0][:-1], key[1]))
    else:
        for kind in ("concepts", "questions"):
            for item in bank.get(kind, []) or []:
                node = item.get("node")
                if node is None:
                    if "whole" not in str(item.get("id", "")).split("-")[0]:
                        errors.append("%s %s has no node" % (kind[:-1], item.get("id")))
                elif node not in numbers:
                    errors.append("%s %s: node %s is not in structure.json"
                                  % (kind[:-1], item.get("id"), node))
                else:
                    per_node[node] = per_node.get(node, 0) + 1
    excluded = {str(e.get("number")) for e in bank.get("excludedNodes", []) or []
                if isinstance(e, dict)}
    for node in structure["nodes"]:
        if node["role"] == "chapter" and node["wordsTotal"] > 300 \
                and node["number"] not in excluded:
            under = any(n.startswith(node["number"] + ".") for n in per_node)
            if node["number"] not in per_node and not under:
                errors.append('chapter %s "%s" has no idea or question'
                              % (node["number"], node["title"][:40]))
    return errors


# ------------------------------------------------- the TOC contract and links

def toc_nodes(toc):
    """Every node of a TOC contract (structure.json, schema `toc`) in reading order, or None."""
    if not isinstance(toc, dict) or toc.get("schema") != "toc" \
            or not isinstance(toc.get("children"), list):
        return None
    out = []

    def walk(children):
        for node in children:
            if isinstance(node, dict):
                out.append(node)
                walk(node.get("children") or [])
    walk(toc["children"])
    return out


def toc_number_of_id(toc, structure):
    """{TOC id: extractor number}, paired by position (the extractor's title line skipped); None when the
    two files differ in length."""
    nodes = toc_nodes(toc)
    listed = [n for n in (structure or {}).get("nodes", []) if isinstance(n, dict)]
    # the extractor lists the book's title line first (no displayNumber, depth 1); it is not a
    # TOC node, like the repo line of the verified file
    if nodes and len(listed) == len(nodes) + 1 and not listed[0].get("displayNumber") \
            and listed[0].get("depth") == 1 and listed[1].get("depth") == 1:
        listed = listed[1:]
    if nodes is None or len(nodes) != len(listed):
        return None
    return {new.get("id"): old.get("number") for old, new in zip(listed, nodes)}


def check_link_file(links, artifact, file_sha, toc_sha, toc_ids):
    """Problems of a book-structure/links/<artifact>.json; also returns {TOC id: entry}."""
    if not isinstance(links, dict):
        return ["links/%s.json is missing or not JSON" % artifact], {}
    errors = []
    if links.get("schema") != "toc-links" or links.get("artifact") != artifact:
        errors.append("links/%s.json is not a %s link file" % (artifact, artifact))
    if file_sha and links.get("sha256") != file_sha:
        errors.append("links/%s.json is stale: its sha256 is not this file" % artifact)
    if toc_sha and links.get("structure") != toc_sha:
        errors.append("links/%s.json is stale: its structure is not this structure.json" % artifact)
    entries = links.get("links") if isinstance(links.get("links"), dict) else {}
    for tid in entries:
        if tid not in toc_ids:
            errors.append("links/%s.json: %s is not a node of structure.json" % (artifact, tid))
    return errors, entries


def contract_inputs(target, artifact, path):
    """(links, toc, file sha256, toc sha256) for the version 2 checks of one book repo."""
    bs = Path(target) / "book-structure"
    toc_path = bs / "structure.json"
    toc = read_json(toc_path)
    links = read_json(bs / "links" / (artifact + ".json"))
    return (links, toc if toc_nodes(toc) is not None else None,
            sha256(path), sha256(toc_path) if toc_path.is_file() else None)


MAX_SHORT_GROUPS = 30
SHORT_TYPES = ("idea", "recall", "misconception", "example", "try")


def check_shorts_contract(doc, structure, links=None, toc=None, doc_sha=None, toc_sha=None):
    """Problems of a shorts.json against the shorts contract (empty = fine).

    Mirrors what the library build needs: contract and version, the link to
    structure.json, 1 to 30 groups of 2 to 5 cards, known card types, a node
    that exists on every group and card, an answer on every recall card and no
    repeated ids. With structure None the structure link and the nodes are not checked.
    Version 2: no group or card has a node; links/shorts.json (`links`) lists, per TOC id, the
    groups and cards of that heading, and every one must be listed."""
    if not isinstance(doc, dict):
        return ["shorts.json is not a JSON object"]
    errors = []
    if doc.get("contract") != "shorts":
        errors.append("contract must be 'shorts' (not %r)" % doc.get("contract"))
    if not re.fullmatch(r"[12]\.\d+\.\d+", str(doc.get("schemaVersion", ""))):
        errors.append("schemaVersion %r must be 1.x.x or 2.x.x" % doc.get("schemaVersion"))
    version2 = str(doc.get("schemaVersion", "")).startswith("2.")
    link = doc.get("structure") or {}
    if structure and link.get("sha256") != structure["source"].get("sha256"):
        errors.append("structure.sha256 is not the sha256 of the structure's source book")
    numbers = {n["number"] for n in structure["nodes"]} if structure and not version2 else None
    linked = {"groups": set(), "cards": set()}
    if version2 and structure:
        number_of = toc_number_of_id(toc, structure)
        if number_of is None:
            errors.append("structure.json is not the TOC contract of extracted-structure.json "
                          "(needed to read links/shorts.json)")
        else:
            link_errors, entries = check_link_file(links, "shorts", doc_sha, toc_sha, set(number_of))
            errors += link_errors
            for entry in entries.values():
                for kind in linked:
                    linked[kind].update(entry.get(kind, []) if isinstance(entry, dict) else [])
    groups = doc.get("groups")
    if not isinstance(groups, list) or not groups:
        return errors + ["no groups"]
    if len(groups) > MAX_SHORT_GROUPS:
        errors.append("%d groups (at most %d)" % (len(groups), MAX_SHORT_GROUPS))
    seen = set()
    for group in groups:
        gid = group.get("id") if isinstance(group, dict) else None
        cards = group.get("cards") if isinstance(group, dict) else None
        if not isinstance(cards, list) or not 2 <= len(cards) <= 5:
            errors.append("group %s needs 2 to 5 cards" % gid)
            continue
        if numbers is not None and group.get("node") not in numbers:
            errors.append("group %s: node %s is not in structure.json" % (gid, group.get("node")))
        if version2 and "node" in group:
            errors.append("group %s still has a node: links live in links/shorts.json" % gid)
        if version2 and structure and gid not in linked["groups"]:
            errors.append("group %s is in no link entry" % gid)
        for card in cards:
            cid = card.get("id") if isinstance(card, dict) else None
            if not isinstance(card, dict) or card.get("type") not in SHORT_TYPES:
                errors.append("card %s has an unknown type" % cid)
                continue
            if cid in seen:
                errors.append("card id %s is repeated" % cid)
            seen.add(cid)
            if numbers is not None and card.get("node") not in numbers:
                errors.append("card %s: node %s is not in structure.json" % (cid, card.get("node")))
            if version2 and "node" in card:
                errors.append("card %s still has a node: links live in links/shorts.json" % cid)
            if version2 and structure and cid not in linked["cards"]:
                errors.append("card %s is in no link entry" % cid)
            if not str(card.get("text", "")).strip():
                errors.append("card %s has no text" % cid)
            if card["type"] == "recall" and not str(card.get("a", "")).strip():
                errors.append("recall card %s has no answer" % cid)
    return errors


def questions_empty(bank):
    """True for a bank that was never filled: a JSON object with no ideas and no questions.

    Such a bank only warns (the book is published and read, Test stays disabled). A bank with
    any content, or one that is not valid JSON, is checked in full and fails on any problem."""
    return isinstance(bank, dict) and not (bank.get("concepts") or bank.get("questions"))


def norm(text):
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def docx_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    return norm(re.sub(r"<[^>]+>", " ", xml))


COVER_NAMES = ("cover.png", "cover.jpg", "cover.jpeg", "cover.webp")


def image_kind(head):
    """'png', 'jpeg', 'webp' from the first bytes of a file, else ''."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return ""


def check_cover(target):
    """21: images/cover.png|jpg|jpeg|webp (any letter case) exists and is a real image."""
    label = "Cover image in images/ (cover.png, .jpg, .jpeg or .webp)"
    images = Path(target) / "images"
    actual = {f.name.lower(): f.name for f in images.iterdir() if f.is_file()} if images.is_dir() else {}
    found = [actual[n] for n in COVER_NAMES if n in actual]  # case-insensitive: cover.JPG counts
    if not found:
        return Result("21", label, FAIL,
                      "none found. Add images/cover.png: the library home page uses it, "
                      "else the cover inside the book file, else a generated cover")
    path = images / found[0]
    kind = image_kind(path.read_bytes()[:16])
    if not kind:
        return Result("21", label, FAIL, "images/%s is not a PNG, JPEG or WebP image" % found[0])
    note = "; also found %s (only %s is used)" % (", ".join(found[1:]), found[0]) if len(found) > 1 else ""
    return Result("21", label, PASS, "images/%s (%s)%s" % (found[0], kind, note))


# ----------------------------------------------------------------- check

class Result:
    def __init__(self, ids, label, mark, detail=""):
        self.ids, self.label, self.mark, self.detail = ids, label, mark, detail

    def as_dict(self):
        return {"checks": self.ids, "label": self.label, "result": self.mark,
                "detail": self.detail}


def short(items, n=5):
    items = list(items)
    more = " (+%d more)" % (len(items) - n) if len(items) > n else ""
    return "; ".join(items[:n]) + more


def manual(ids, label, target, key, filename):
    state, _ = report_state(target, key)
    if state == "verified":
        return Result(ids, label, PASS, "`%s` confirms it" % filename)
    if state == "rejected":
        return Result(ids, label, REJECTED, "`%s` says verified: false" % filename)
    if state == "unclear":
        return Result(ids, label, WAIT, "`%s` has content but no `verified: true`" % filename)
    return Result(ids, label, WAIT, "`%s` is %s, so not verified yet" % (filename, state))


def check(target):
    target = Path(target)
    results = []
    structure = read_json(structure_path(target))
    refs = target / "references"

    # 1 + 8: whitelist
    stray = sorted(p.name for p in target.iterdir()
                   if p.name != ".git" and p.name not in WHITELIST)
    gh_stray = []
    if (target / ".github").is_dir():
        gh_stray = sorted(str(p.relative_to(target)) for p in all_files(target / ".github")
                          if p.relative_to(target / ".github").as_posix()
                          not in ["workflows/" + n for n in WORKFLOWS])
    missing = [n for n in ("workflows/" + w for w in WORKFLOWS)
               if not (target / ".github" / n).is_file()]
    problems = ["not allowed: " + short(stray)] if stray else []
    if gh_stray:
        problems.append(".github has extra files: " + short(gh_stray))
    if missing:
        problems.append("missing in .github: " + short(missing))
    for needed in ("book-structure", "references", "ReadMe.md"):
        if not (target / needed).exists():
            problems.append("missing `%s`" % needed)
    results.append(Result("1, 8", "Data only, whitelisted paths",
                          FAIL if problems else PASS, "; ".join(problems) or
                          "only whitelisted paths, and only the release workflow"))

    # 9: references
    problems = []
    warnings = []   # missing notes never break the build
    books = [f for f in ("epub", "pdf", "docx") if (refs / ("book." + f)).is_file()]
    notes = [f for f in ("epub", "pdf", "docx") if (refs / ("notes." + f)).is_file()]
    if not books:
        problems.append("no book.epub, book.pdf or book.docx")
    if sorted(set(("epub", "pdf", "docx")) - set(notes)):
        warnings.append("notes missing: " + ", ".join(
            "notes." + f for f in ("epub", "pdf", "docx") if f not in notes))
    extra = sorted(p.relative_to(refs).as_posix() for p in all_files(refs)
                   if p.name not in ["book." + f for f in ("epub", "pdf", "docx")] +
                   ["notes." + f for f in ("epub", "pdf", "docx")]) if refs.is_dir() else []
    if extra:
        problems.append("other files in references: " + short(extra))
    results.append(Result("9", "references: 1 book copy (at least one format), 3 notes (notes optional: a gap only warns)",
                          FAIL if problems else WARN if warnings else PASS,
                          "; ".join(problems + warnings) or
                          "book: %s; notes: epub, pdf, docx" % ", ".join(books)))

    # 10: structure + book.json against the contracts
    problems = []
    structure_errors = ["missing"]
    if structure is None:
        problems.append("book-structure/structure.json is missing or not JSON")
    else:
        structure_errors = check_structure_contract(structure)
        problems += structure_errors
        src = structure.get("source") or {}
        if isinstance(src, dict) and src.get("format") in ("epub", "pdf", "docx"):
            book = refs / ("book." + src["format"])
            if book.is_file() and src.get("sha256") and sha256(book) != src["sha256"]:
                problems.append("source.sha256 does not match references/book.%s (stale)" % src["format"])
            elif src.get("file") not in ("book." + src["format"],) and book.is_file():
                problems.append("source.file is %r, expected book.%s" % (src.get("file"), src["format"]))
    book_json = read_json(target / "book-structure" / "book.json")
    if book_json is None:
        problems.append("book-structure/book.json is missing or not JSON")
    else:
        problems += check_book_contract(book_json)
    results.append(Result("10", "book-structure matches the structure and book-details contracts (mismatches only warn)",
                          WARN if problems else PASS, short(problems, 6) if problems else
                          "structure.json %s, %d nodes; book.json ok" % (
                              structure.get("schemaVersion"), len(structure["nodes"]))))

    # 11 / 12: structure, TOC
    state, text = report_state(target, "structure")
    nodes = verified_nodes(text) if state == "verified" else None
    compare = None
    if nodes is not None and structure and isinstance(structure.get("nodes"), list):
        have = [(n.get("number"), n.get("title")) for n in structure["nodes"] if isinstance(n, dict)]
        diff = [a for a in nodes if a not in have]
        compare = "your verified list differs from structure.json in %d node(s): %s" % (
            len(diff), short("%s %s" % a for a in diff)) if diff else None
    r11 = manual("11", "Structure reviewed by you", target, "structure", REPORT_FILES["structure"])
    if compare:
        r11 = Result("11", r11.label, FAIL, compare)
    results.append(r11)
    results.append(manual("12", "TOC reviewed and approved in the library app",
                          target, "structure", REPORT_FILES["structure"]))

    # 13 / 14: notes
    notes_docx = refs / "notes.docx"
    if not notes_docx.is_file():
        results.append(Result("13", "Notes match the verified structure", WARN,
                              "no references/notes.docx: notes not generated yet; the book can still be "
                              "published and read, the Notes button stays disabled"))
    elif not structure or not isinstance(structure.get("nodes"), list):
        results.append(Result("13", "Notes match the verified structure", SKIP, "no usable structure.json"))
    else:
        text = docx_text(notes_docx)
        if text is None:
            results.append(Result("13", "Notes match the verified structure", FAIL, "notes.docx cannot be read"))
        elif not text.strip():
            results.append(Result("13", "Notes match the verified structure", WARN,
                                  "references/notes.docx is empty: notes not generated yet; the Notes "
                                  "button stays disabled"))
        else:
            units = nodes if nodes is not None else None
            if units is None:
                units = [(n.get("number"), n.get("title") or "") for n in structure["nodes"]
                         if isinstance(n, dict) and n.get("role") in ("part", "chapter", "appendix")]
            else:
                roles = {n.get("number"): n.get("role") for n in structure["nodes"]
                         if isinstance(n, dict)}
                units = [u for u in units if roles.get(u[0]) in ("part", "chapter", "appendix")]
            lost = ["%s %s" % u for u in units if norm(u[1]) and norm(u[1]) not in text]
            basis = "your verified structure" if nodes is not None else "structure.json (not verified by you yet)"
            results.append(Result("13", "Notes match the verified structure",
                                  FAIL if lost else PASS,
                                  ("%d of %d headings not found in notes.docx: %s" % (
                                      len(lost), len(units), short(lost))) if lost else
                                  "all %d part/chapter/appendix headings are in notes.docx; basis: %s" % (
                                      len(units), basis)))
    results.append(manual("14", "Notes reviewed and approved in the library app",
                          target, "notes", REPORT_FILES["notes"]))

    # 15 / 16: questions
    qpath = target / "questions.json"
    if not qpath.is_file():
        results.append(Result("15", "Questions match the verified structure", WARN,
                              "no questions.json: questions not generated yet; the book can still be "
                              "published and read, the Test button stays disabled"))
    elif questions_empty(read_json(qpath)):
        results.append(Result("15", "Questions match the verified structure", WARN,
                              "questions.json has no ideas or questions: not generated yet; the Test "
                              "button stays disabled"))
    elif structure_errors:
        results.append(Result("15", "Questions match the verified structure", SKIP,
                              "structure.json does not match its contract (see 10)"))
    else:
        bank = read_json(qpath)
        errors = ["questions.json is not valid JSON"] if bank is None else \
            check_questions_contract(bank, structure, *contract_inputs(target, "quiz", qpath))
        results.append(Result("15", "Questions match the verified structure and the questions contract",
                              FAIL if errors else PASS, short(errors, 6) if errors else
                              "questions contract ok, every item points at a structure node"))
    results.append(manual("16", "Question categories and structure match reviewed and approved",
                          target, "questions", REPORT_FILES["questions"]))

    # 17: shorts (the Shorts tab; optional like questions)
    spath = target / "shorts.json"
    label = "Shorts match the verified structure and the shorts contract"
    if not spath.is_file():
        results.append(Result("17", label, WARN,
                              "no shorts.json: shorts not written yet; the book can still be "
                              "published and read, the Shorts tab skips it"))
    elif structure_errors:
        results.append(Result("17", label, SKIP,
                              "structure.json does not match its contract (see 10)"))
    else:
        doc = read_json(spath)
        errors = ["shorts.json is not valid JSON"] if doc is None else \
            check_shorts_contract(doc, structure, *contract_inputs(target, "shorts", spath))
        results.append(Result("17", label, FAIL if errors else PASS,
                              short(errors, 6) if errors else
                              "shorts contract ok, %d groups, %d cards, every one points at a "
                              "structure node" % (len(doc["groups"]),
                                                  sum(len(g["cards"]) for g in doc["groups"]))))

    # 18: the shorts sign-off, like 16 for the questions
    results.append(manual("18", "Shorts reviewed and approved by you", target, "shorts",
                          REPORT_FILES["shorts"]))

    # 20: the book files
    results.append(manual("20", "Book epub/pdf/docx verified by you", target, "book", REPORT_FILES["book"]))

    # 21: cover image
    results.append(check_cover(target))
    return results


def render(results, heading="Book checklist"):
    lines = ["### %s" % heading, "", "| # | Check | Result | Detail |", "|---|---|---|---|"]
    for r in results:
        lines.append("| %s | %s | %s | %s |" % (r.ids, r.label, r.mark, r.detail.replace("|", "\\|")))
    lines += ["", "✅ ok, ❌ failed, ⚠️ warning (does not fail the run), ⏳ waiting for you, 🚫 you rejected it, ⚪ skipped (nothing to check yet)"]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- cli

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tidy")
    t.add_argument("target")
    t.add_argument("bundle")
    t.add_argument("--report", required=True)
    c = sub.add_parser("check")
    c.add_argument("target")
    c.add_argument("--report", required=True)
    c.add_argument("--json")
    args = parser.parse_args(argv)

    if args.cmd == "tidy":
        log, warn = tidy(args.target, args.bundle)
        lines = ["### Changes to the files", ""]
        lines += ["- " + item for item in log] or ["- none: the files already match"]
        if warn:
            lines += ["", "### Warnings", ""] + ["- " + w for w in warn]
        Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf8")
        print("\n".join(lines))
        return 0

    results = check(args.target)
    text = render(results)
    Path(args.report).write_text(text, encoding="utf8")
    if args.json:
        Path(args.json).write_text(json.dumps([r.as_dict() for r in results], indent=1))
    print(text)
    return 1 if any(r.mark == FAIL for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
