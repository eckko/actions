#!/usr/bin/env python3
"""The artifact table of a book repo, for the library's book_status tool.

  book_artifacts.py collect REPO_DIR [--repo NAME] [--owner OWNER] [--branch B]
                          [--private true|false] [--topics a,b]
      Prints one book as JSON: {repo, name, url, branch, private, authors,
      topics, sha, checked, rows}. REPO_DIR is a git clone with its history (blobs may be fetched on
      demand: `git clone --filter=blob:none --no-checkout`).
        repo     NAME, else the folder name of REPO_DIR
        name     book-structure/book.json title, else structure.json
                 metadata title, else the repo name
        url      https://github.com/OWNER/NAME (OWNER, else the clone's origin)
        branch   the default branch (--branch), private = true/false/null
        authors  book-structure/book.json authors
        topics   the repo's GitHub topics (--topics)
        sha      the commit that was checked (HEAD), checked = when (UTC)

  book_artifacts.py merge --out FILE REPO=JSON ...
      Collects several books into {"v": 1, "at": iso, "books": {repo: {...}}}.
      Each JSON is the output of `collect`; the old rows-only list still works
      and is stored as {"rows": [...]}.

  book_artifacts.py summary FILE
      Prints a markdown table of FILE (the output of merge): per book, how many
      rows are ok, bad and cannot be checked yet, and which rows are bad.

  book_artifacts.py upload FILE
      Puts FILE in the library's R2 bucket at admin/artifacts.json (the
      R2_* variables of Refresh library), keeping the books the bucket's copy
      has and FILE does not. The Worker reads it; it holds statuses, dates,
      counts and file names, never book text.

Rows (in this order), each {"k", "s", "at", "c"} and, for the tag, "v":
  s = "ok"   exists / matches
      "bad"  an expected file is missing, or it exists and does not match
      "na"   cannot be checked yet
  at = date (YYYY-MM-DD) of the last commit touching the file (for a match,
       the later of the file and user-verified-structure.md)

  cover                      images/cover.png|jpg|jpeg|webp (any letter case)
  book.epub, book.pdf        references/book.epub|pdf; a missing one is na when
                             another of pdf, epub or docx exists, bad when none does
  user-verified-structure.md book-structure/user-reports/user-verified-structure.md
                             ok when its first line is `verified: true`;
                             without it: na (pending review) when the file has
                             at least one numbered TOC line, bad when the file
                             is missing or has no TOC line (a TOC still has to
                             be uploaded)
  TOC                        structure.json nodes equal the verified TOC
                             (number and title, both ways)
  notes.pdf/epub/docx        file exists and has every part, chapter and
                             appendix title of the verified TOC
  questions                  questions.json exists and covers every chapter of
                             the verified TOC (more than 300 words, not listed
                             under excludedNodes)
  shorts.json                shorts.json exists and keeps the shorts contract (1 to 30
                             groups of 2 to 5 cards; the structure link and every node
                             are checked when structure.json can be read); na when the
                             file is not there yet, bad when it breaks the contract; the comment
                             ends "signed off by you" when user-verified-shorts.md starts
                             with `verified: true`, else "not signed off yet"
  latest tag                 newest tag of the repo (v = its name)
  latest commit              HEAD of the default branch (v = short id, at = its
                             date, comment = the subject line, 80 characters)

The match rows are "na" until the verified TOC is ok. A missing file is "bad".
Comments hold counts, chapter numbers and file names only (no chapter titles).
"""

import argparse
import html
import io
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

# `python3 -I` leaves the script's folder off sys.path, so add it before
# importing the sibling tools.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_repo  # noqa: E402

ARTIFACTS = ("cover", "book.epub", "book.pdf", "user-verified-structure.md",
             "TOC", "notes.pdf", "notes.epub", "notes.docx", "questions",
             "shorts.json", "latest tag", "latest commit")
COVER_NAMES = ("cover.png", "cover.jpg", "cover.jpeg", "cover.webp")
VERIFIED = "book-structure/user-reports/user-verified-structure.md"
STRUCTURE = "book-structure/structure.json"
EXTRACTED = "book-structure/extracted-structure.json"
FLAG = "verified: true"
UNIT_ROLES = ("part", "chapter", "appendix")
QUESTION_MIN_WORDS = 300
ARTIFACTS_KEY = "admin/artifacts.json"
DETAILS = "book-structure/book.json"


# ---------------------------------------------------------------- the repo

class GitRepo:
    """Reads a git clone: file lists, contents and last-commit dates."""

    def __init__(self, directory):
        self.directory = str(directory)

    def _git(self, *args, check=True):
        out = subprocess.run(["git", "-C", self.directory, *args],
                             capture_output=True, check=False)
        if check and out.returncode != 0:
            raise RuntimeError("git %s failed: %s" % (
                args[0], out.stderr.decode("utf8", "replace").strip()[:200]))
        return out.stdout if out.returncode == 0 else b""

    def files(self):
        """All file paths at HEAD."""
        raw = self._git("ls-tree", "-r", "-z", "--name-only", "HEAD")
        return [p for p in raw.decode("utf8", "replace").split("\0") if p]

    def read(self, path):
        data = self._git("show", "HEAD:" + path, check=False)
        return data if data or path in self.files() else None

    def date(self, path):
        """YYYY-MM-DD of the last commit that touched the path, or ''."""
        return self._git("log", "-1", "--format=%cs", "--", path,
                         check=False).decode().strip()

    def head(self):
        """Full id of HEAD, or ''."""
        return self._git("rev-parse", "HEAD", check=False).decode().strip()

    def origin(self):
        """The origin url of the clone, or ''."""
        return self._git("remote", "get-url", "origin",
                         check=False).decode("utf8", "replace").strip()

    def latest_commit(self):
        """(short id, date, subject) of HEAD, or None."""
        raw = self._git("log", "-1", "--format=%h|%cs|%s", "HEAD",
                        check=False).decode("utf8", "replace").strip()
        if not raw:
            return None
        short_id, day, subject = raw.split("|", 2)
        return short_id, day, subject

    def latest_tag(self):
        """(name, date, short commit) of the newest tag, or None."""
        raw = self._git(
            "for-each-ref", "--sort=-creatordate", "--count=1",
            "--format=%(refname:short)|%(creatordate:short)|"
            "%(*objectname:short)|%(objectname:short)", "refs/tags",
            check=False).decode().strip()
        if not raw:
            return None
        name, day, peeled, direct = raw.split("|")
        return name, day, peeled or direct


# ------------------------------------------------------------------ parsing

def norm(text):
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


TREE_LINE = re.compile(r"[├└]\u2500*[\u2500\- ]*")
TREE_ICONS = "\U0001F4C2\U0001F4C4\U0001F4C1\U0001F4D5\U0001F4D6\U0001F4DA"
# the page note a PDF-first verified TOC puts after each title: `Title · PDF p. 34`
PAGE_NOTE = re.compile(r"\s*\u00b7\s*PDF\s+pp?\.\s*[0-9ivxlcdm]+(?:\s*[-\u2013]\s*[0-9ivxlcdm]+)?\s*$",
                       re.IGNORECASE)


def tree_nodes(text):
    """[(number, title)] from a tree export (`├── [1.2] 📂 Title   ← 9 words`,
    or with a page note, `├── [1.2] 📂 Title · PDF p. 34`; the note is not part of the title).

    The numbers typed in the file are the user's own and are ignored; each
    line gets the number structure.json gives it, by position: the first
    top-level line is 1, its first child 1.1, and so on. The root line (no
    connector) is skipped."""
    out, counters = [], []
    for line in text.splitlines():
        hit = re.search(r"[├└]", line)
        if not hit or "\u2500" not in line:
            continue
        depth = hit.start() // 4 + 1
        rest = line[hit.end():].lstrip("\u2500- ")
        rest = re.sub(r"\s*(?:←|⬅).*$", "", rest)
        rest = PAGE_NOTE.sub("", rest)
        rest = re.sub(r"^\[[0-9A-Za-z.]+\]\s*", "", rest).strip().lstrip(TREE_ICONS).strip()
        if not rest:
            continue
        del counters[depth:]
        while len(counters) < depth:
            counters.append(0)
        counters[depth - 1] += 1
        out.append((".".join(str(c) for c in counters), rest))
    return out


def bare(title):
    """A title as compared: without its printed number (`1.2 Title`)."""
    return norm(re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", title))


def toc_nodes(text):
    """[(number, title)] from the numbered lines of the verified TOC file.

    Accepted: `- 1.2 Title`, `- **1.2** Title`, `| 1.2 | Title |`, `1.2 Title`.
    A trailing note like `_(toc+class:h2c1)_` is dropped.
    """
    out = tree_nodes(text)
    if out:
        return out
    for line in text.splitlines():
        hit = (re.match(r"^\s*[-*+]\s+\**(\d+(?:\.\d+)*)\.?\**\s+(\S.*?)\s*$", line)
               or re.match(r"^\s*\|\s*(\d+(?:\.\d+)*)\s*\|\s*(\S.*?)\s*\|?\s*$", line)
               or re.match(r"^\s*(\d+(?:\.\d+)*)\.?\s+(\S.*?)\s*$", line))
        if not hit:
            continue
        title = re.sub(r"\s+_\(.*\)_\s*$", "", hit.group(2)).strip(" *_")
        title = PAGE_NOTE.sub("", title).strip(" *_")
        if title:
            out.append((hit.group(1), title))
    return out


def signed_off(repo, lower, kind):
    """True when book-structure/user-reports/user-verified-<kind>.md starts
    with `verified: true`."""
    path = lower.get("book-structure/user-reports/user-verified-%s.md" % kind)
    data = repo.read(path) if path else None
    return bool(data) and flagged(data.decode("utf8", "replace"))


def flagged(text):
    """True when the first non-empty line is `verified: true` (any case)."""
    for line in text.lstrip("\ufeff").splitlines():
        if line.strip():
            return re.fullmatch(r"verified:\s*true", line.strip(), re.I) is not None
    return False


def lines_of(text):
    return [ln for ln in text.splitlines() if ln.strip()]


def short(items, n=6):
    items = list(items)
    more = " (+%d more)" % (len(items) - n) if len(items) > n else ""
    return ", ".join(items[:n]) + more


def latest(*days):
    return max([d for d in days if d] or [""])


def row(key, state, at="", comment="", value=None):
    out = {"k": key, "s": state, "at": at, "c": comment}
    if value:
        out["v"] = value
    return out


# ------------------------------------------------------------ text of notes

def tags_to_text(raw):
    return norm(html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def docx_text(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return tags_to_text(z.read("word/document.xml").decode("utf8", "replace"))
    except (KeyError, zipfile.BadZipFile):
        return None


def epub_text(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = [tags_to_text(z.read(name).decode("utf8", "replace"))
                     for name in sorted(z.namelist())
                     if name.lower().endswith((".xhtml", ".html", ".htm"))]
    except zipfile.BadZipFile:
        return None
    return " ".join(parts) if parts else None


def pdf_text_reader(data):
    """(titles, pages) of a PDF: bookmark titles now, page text on demand."""
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    titles = []

    def walk(items):
        for item in items:
            if isinstance(item, list):
                walk(item)
            else:
                titles.append(getattr(item, "title", "") or "")
    try:
        walk(reader.outline)
    except Exception:                      # a broken outline is just no outline
        titles = []

    def pages():
        return " ".join(norm(page.extract_text() or "") for page in reader.pages)
    return norm(" ".join(titles)), pages


def missing_headings(units, data, kind):
    """Units whose title is not in the notes file, or None when unreadable."""
    if kind == "pdf":
        try:
            outline, pages = pdf_text_reader(data)
        except Exception:
            return None
        lost = [u for u in units if norm(u[1]) not in outline]
        if lost:
            body = pages()
            lost = [u for u in lost if norm(u[1]) not in body]
        return lost
    text = docx_text(data) if kind == "docx" else epub_text(data)
    if text is None:
        return None
    return [u for u in units if norm(u[1]) not in text]


# --------------------------------------------------------------- the rows

def contract_nodes(repo, lead=None):
    """[(number, title)] of structure.json when it is a TOC contract with nodes, else None.

    Numbers follow position, as in tree_nodes: the first top-level node is 1, its first child 1.1.
    `lead` is the book's title line, which a verified tree can list first but the contract leaves
    out; it becomes node 1 and the contract's top level starts at 2."""
    data = repo.read(STRUCTURE)
    try:
        doc = json.loads(data.decode("utf8")) if data else None
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("schema") != "toc" or not doc.get("children"):
        return None
    out = []

    def walk(children, prefix):
        for i, child in enumerate(children, 1):
            if not isinstance(child, dict):
                continue
            number = "%s%d" % (prefix, i + (1 if lead and not prefix else 0))
            out.append((number, str(child.get("title") or "")))
            walk(child.get("children") or [], number + ".")
    walk(doc["children"], "")
    return ([("1", lead)] + out if lead and out else out) or None


def structure_of(repo):
    """The extractor's headings: extracted-structure.json once the book has a
    TOC contract (structure.json is then the contract), else structure.json."""
    data = repo.read(EXTRACTED) or repo.read(STRUCTURE)
    try:
        doc = json.loads(data.decode("utf8")) if data else None
    except ValueError:
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("nodes"), list) else None


def build(repo):
    """The rows of one book (a list in ARTIFACTS order)."""
    paths = repo.files()
    lower = {p.lower(): p for p in paths}
    rows = {}

    # cover
    found = [lower["images/" + n] for n in COVER_NAMES if "images/" + n in lower]
    rows["cover"] = (row("cover", "ok", repo.date(found[0]), found[0])
                     if found else row("cover", "bad", "", "no cover.* in images/"))

    # the book files
    # One of pdf, epub or docx is enough: a missing one is wrong only when
    # none of the three exists.
    have = [e for e in ("epub", "pdf", "docx") if "references/book." + e in lower]
    for ext in ("epub", "pdf"):
        path = lower.get("references/book." + ext)
        if path:
            rows["book." + ext] = row("book." + ext, "ok", repo.date(path), path)
        elif have:
            rows["book." + ext] = row("book." + ext, "na", "",
                                      "not needed: book.%s exists" % have[0])
        else:
            rows["book." + ext] = row("book." + ext, "bad", "", "not added")

    # the verified TOC
    verified_path = lower.get(VERIFIED)
    verified_text = ""
    if verified_path:
        data = repo.read(verified_path)
        verified_text = data.decode("utf8", "replace") if data else ""
    vday = repo.date(verified_path) if verified_path else ""
    count = len(lines_of(verified_text))
    has_flag = flagged(verified_text)
    all_nodes = toc_nodes(verified_text)
    nodes = all_nodes if has_flag else []
    if not verified_path:
        rows["user-verified-structure.md"] = row(
            "user-verified-structure.md", "bad", "", "file missing")
        ok = False
    elif has_flag:
        rows["user-verified-structure.md"] = row(
            "user-verified-structure.md", "ok", vday,
            "verified: %d lines, %d TOC nodes" % (count, len(nodes)))
        ok = True
    elif all_nodes:
        rows["user-verified-structure.md"] = row(
            "user-verified-structure.md", "na", vday,
            "pending review: %d TOC nodes, the first line is not `%s`"
            % (len(all_nodes), FLAG))
        ok = False
    else:
        rows["user-verified-structure.md"] = row(
            "user-verified-structure.md", "bad", vday,
            "no TOC in the file (%d lines): upload your TOC" % count)
        ok = False

    structure = structure_of(repo)
    roles = {}
    words = {}
    if structure:
        for n in structure["nodes"]:
            if isinstance(n, dict):
                roles[n.get("number")] = n.get("role")
                words[n.get("number")] = n.get("wordsTotal") or 0
    sday = repo.date(EXTRACTED if repo.read(EXTRACTED) else STRUCTURE) if structure else ""
    top = sum(1 for n in (structure or {"nodes": []})["nodes"]
              if isinstance(n, dict) and n.get("depth") == 1)
    shape = ("%d top-level entries, %d nodes" % (top, len(structure["nodes"]))
             if structure else "structure.json missing or unreadable")

    # TOC
    if not structure:
        rows["TOC"] = row("TOC", "bad", "", shape)
    elif not ok:
        rows["TOC"] = row("TOC", "na", sday, "nothing to compare; " + shape)
    else:
        # a book on the TOC contract is compared with the contract (the user's own titles); the
        # extractor's headings can carry printed prefixes ("PART 1:", "Chapter 1:") the user left out
        contract = contract_nodes(repo)
        if contract and len(nodes) == len(contract) + 1:
            contract = contract_nodes(repo, lead=nodes[0][1])
        have = ({(num, bare(title)) for num, title in contract} if contract else
                {(n.get("number"), bare(n.get("title") or ""))
                 for n in structure["nodes"] if isinstance(n, dict)})
        want = {(num, bare(title)) for num, title in nodes}
        gone = sorted(want - have)
        extra = sorted(have - want)
        at = latest(sday, vday)
        if gone or extra:
            parts = []
            if gone:
                parts.append("not in structure.json: " + short(n for n, _ in gone))
            if extra:
                parts.append("not in your TOC: " + short(n for n, _ in extra))
            rows["TOC"] = row("TOC", "bad", at, "; ".join(parts) + "; " + shape)
        else:
            rows["TOC"] = row("TOC", "ok", at, "matches; " + shape)

    # the units a verified TOC asks the notes and the questions to cover
    notes_units = [(n, t) for n, t in nodes if roles.get(n) in UNIT_ROLES]
    chapter_units = [(n, t) for n, t in nodes if roles.get(n) == "chapter"
                     and words.get(n, 0) > QUESTION_MIN_WORDS]

    # the notes
    for kind in ("pdf", "epub", "docx"):
        key = "notes." + kind
        path = lower.get("references/" + key)
        if not path:
            rows[key] = row(key, "bad", "", "file not found")
            continue
        day = repo.date(path)
        if not ok or not structure:
            rows[key] = row(key, "na", day,
                            "nothing to compare" if not ok else
                            "nothing to compare: structure.json missing")
            continue
        if not notes_units:
            rows[key] = row(key, "na", day,
                            "your TOC has no part, chapter or appendix in structure.json")
            continue
        lost = missing_headings(notes_units, repo.read(path) or b"", kind)
        at = latest(day, vday)
        if lost is None:
            rows[key] = row(key, "bad", at, "file cannot be read")
        elif lost:
            rows[key] = row(key, "bad", at, "%d of %d chapters missing: %s" % (
                len(lost), len(notes_units), short(n for n, _ in lost)))
        else:
            rows[key] = row(key, "ok", at, "all %d chapters found" % len(notes_units))

    # the questions
    qpath = lower.get("questions.json")
    if not qpath:
        rows["questions"] = row("questions", "bad", "", "file not found")
    else:
        qday = repo.date(qpath)
        try:
            bank = json.loads((repo.read(qpath) or b"").decode("utf8"))
        except ValueError:
            bank = None
        questions = bank.get("questions") if isinstance(bank, dict) else None
        if not isinstance(questions, list):
            rows["questions"] = row("questions", "bad", qday, "file cannot be read")
        elif not questions:
            rows["questions"] = row("questions", "bad", qday, "no questions yet")
        elif not ok or not structure:
            rows["questions"] = row("questions", "na", qday,
                                    "nothing to compare; %d questions in total" % len(questions))
        else:
            covered_nodes = {str(q.get("node")) for q in questions
                             if isinstance(q, dict) and q.get("node") is not None}
            covered_titles = {norm(str(q.get(k))) for q in questions
                              if isinstance(q, dict) for k in ("unitTitle", "unit")
                              if q.get(k)} - {""}
            excluded = {str(e.get("number")) for e in bank.get("excludedNodes") or []
                        if isinstance(e, dict)}

            def covered(number, title):
                if number in covered_nodes or any(
                        c.startswith(number + ".") for c in covered_nodes):
                    return True
                text = norm(title)
                return any(t in text or text in t for t in covered_titles)
            lost = [u for u in chapter_units
                    if u[0] not in excluded and not covered(*u)]
            at = latest(qday, vday)
            total = "%d questions in total" % len(questions)
            if lost:
                rows["questions"] = row("questions", "bad", at,
                                        "%d of %d chapters have no questions: %s; %s" % (
                                            len(lost), len(chapter_units),
                                            short(n for n, _ in lost), total))
            else:
                rows["questions"] = row("questions", "ok", at, "all %d chapters covered; %s" % (
                    len(chapter_units), total))

    # the shorts
    spath = lower.get("shorts.json")
    if not spath:
        rows["shorts.json"] = row("shorts.json", "na", "", "not written yet")
    else:
        sday = repo.date(spath)
        try:
            doc = json.loads((repo.read(spath) or b"").decode("utf8"))
        except ValueError:
            doc = None
        if not isinstance(doc, dict):
            rows["shorts.json"] = row("shorts.json", "bad", sday, "file cannot be read")
        else:
            known = None
            if structure and isinstance(structure.get("source"), dict):
                known = {"source": structure["source"], "nodes": [
                    n for n in structure["nodes"] if isinstance(n, dict) and "number" in n]}
            toc_bytes = repo.read(STRUCTURE) or b""
            try:
                toc = json.loads(toc_bytes.decode("utf8")) if toc_bytes else None
            except ValueError:
                toc = None
            try:
                links = json.loads((repo.read("book-structure/links/shorts.json") or b"").decode("utf8"))
            except ValueError:
                links = None
            problems = book_repo.check_shorts_contract(
                doc, known, links, toc if book_repo.toc_nodes(toc) is not None else None,
                hashlib.sha256(repo.read(spath) or b"").hexdigest(),
                hashlib.sha256(toc_bytes).hexdigest() if toc_bytes else None)
            groups = doc.get("groups") if isinstance(doc.get("groups"), list) else []
            cards = sum(len(g.get("cards") or []) for g in groups if isinstance(g, dict))
            total = "%d groups, %d cards" % (len(groups), cards)
            rows["shorts.json"] = (
                row("shorts.json", "bad", sday, "%d problems: %s; %s" % (
                    len(problems), short(problems, 3), total)) if problems
                else row("shorts.json", "ok", sday, total + "; " + (
                    "signed off by you" if signed_off(repo, lower, "shorts")
                    else "not signed off yet")))

    # the latest tag
    tag = repo.latest_tag()
    rows["latest tag"] = (row("latest tag", "ok", tag[1], "commit " + tag[2], tag[0])
                          if tag else row("latest tag", "na", "", "no tag yet"))
    commit = repo.latest_commit()
    rows["latest commit"] = (
        row("latest commit", "ok", commit[1], commit[2][:80], commit[0])
        if commit else row("latest commit", "na", "", "no commit"))
    return [rows[name] for name in ARTIFACTS]


# --------------------------------------------------------- the book's card

def json_of(repo, path):
    """A JSON object from the repo, or None when missing or not an object."""
    data = repo.read(path)
    try:
        doc = json.loads(data.decode("utf8")) if data else None
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def github_url(origin):
    """https://github.com/OWNER/NAME from a clone's origin, or ''."""
    hit = re.match(r"^(?:https://(?:[^@/]+@)?|git@)github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$",
                   origin)
    return "https://github.com/" + hit.group(1) if hit else ""


def describe(repo, name, topics=(), owner="", now=None, branch="", private=None):
    """One book as stored in admin/artifacts.json:
    {repo, name, url, branch, private, authors, topics, sha,
    checked, rows}."""
    details = json_of(repo, DETAILS) or {}
    structure = structure_of(repo) or {}
    meta = structure.get("metadata")
    title = (details.get("title") if isinstance(details.get("title"), str) else "").strip()
    if not title and isinstance(meta, dict) and isinstance(meta.get("title"), str):
        title = meta["title"].strip()
    authors = details.get("authors")
    authors = [a.strip() for a in authors if isinstance(a, str) and a.strip()] \
        if isinstance(authors, list) else []
    now = now or datetime.now(timezone.utc)
    return {"repo": name,
            "name": title or name,
            "url": ("https://github.com/%s/%s" % (owner, name)) if owner
                   else github_url(repo.origin()),
            "branch": branch or "",
            "private": private,
            "authors": authors,
            "topics": [t for t in topics if t],
            "sha": repo.head(),
            "checked": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rows": build(repo)}


# ------------------------------------------------------------------- CLI

def merge(pairs):
    books = {}
    for pair in pairs:
        name, _, path = pair.partition("=")
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
        if isinstance(doc, list):              # the old format: rows only
            doc = {"rows": doc}
        if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list):
            raise ValueError("%s: expected a book with a rows list" % path)
        books[name] = doc
    return {"v": 1, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "books": books}


def summary(doc):
    """A markdown table: one line per book with its ok / bad / na counts."""
    lines = ["| Book | Name | ok | bad | na | Bad rows |", "|---|---|---|---|---|---|"]
    for repo, book in sorted((doc.get("books") or {}).items()):
        rows = [r for r in book.get("rows") or [] if isinstance(r, dict)]
        count = {s: sum(1 for r in rows if r.get("s") == s) for s in ("ok", "bad", "na")}
        bad = ", ".join(r.get("k", "?") for r in rows if r.get("s") == "bad") or "-"
        name = str(book.get("name") or repo).replace("|", "/")
        lines.append("| `%s` | %s | %d | %d | %d | %s |" % (
            repo, name, count["ok"], count["bad"], count["na"], bad))
    return "\n".join(lines)


def statuses(book):
    """{artifact: "ok"|"bad"|"na"} of a book's rows."""
    rows = book.get("rows") if isinstance(book, dict) else None
    return {r["k"]: r.get("s") for r in rows or []
            if isinstance(r, dict) and "k" in r}


def with_previous(old, new):
    """The new entry plus `prev` (the statuses before the latest change) and
    `prevAt` (when they were checked), so the library's status_diff can say
    what moved. A run that changes nothing keeps the earlier `prev`."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return new
    before, now = statuses(old), statuses(new)
    if before and before != now:
        return {**new, "prev": before,
                "prevAt": old.get("checked") or old.get("prevAt") or ""}
    if old.get("prev"):
        return {**new, "prev": old["prev"], "prevAt": old.get("prevAt", "")}
    return new


def upload(path):
    """Put the file in the bucket. Books already in the bucket's copy and not in
    this one are kept, so a run for one repo (or a repo that could not be read)
    never erases the others."""
    sys.path.insert(0, str(PurePosixPath(__file__).parent))
    import publish_r2
    with open(path, "rb") as handle:
        new = json.load(handle)
    client = publish_r2.make_client()
    bucket = os.environ["R2_BUCKET"]
    try:
        old = json.loads(client.get_object(Bucket=bucket, Key=ARTIFACTS_KEY)["Body"].read())
    except Exception as problem:               # first run: nothing there yet
        if not publish_r2.is_missing(problem):
            raise
        old = {}
    books = dict(old.get("books") or {}) if isinstance(old, dict) else {}
    for name, book in new["books"].items():
        books[name] = with_previous(books.get(name), book)
    body = json.dumps({**new, "books": books}, indent=1, sort_keys=True).encode()
    client.put_object(Bucket=bucket, Key=ARTIFACTS_KEY, Body=body,
                      ContentType="application/json")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("collect")
    one.add_argument("repo_dir")
    one.add_argument("--repo", help="the repo name (default: the folder name)")
    one.add_argument("--owner", default="", help="for the url (default: the clone's origin)")
    one.add_argument("--branch", default="", help="the default branch")
    one.add_argument("--private", default="", choices=("", "true", "false"))
    one.add_argument("--topics", default="", help="the repo's GitHub topics, comma separated")
    many = sub.add_parser("merge")
    many.add_argument("--out", required=True)
    many.add_argument("pairs", nargs="*")
    show = sub.add_parser("summary")
    show.add_argument("file")
    up = sub.add_parser("upload")
    up.add_argument("file")
    args = parser.parse_args(argv)
    if args.command == "collect":
        name = args.repo or os.path.basename(os.path.normpath(args.repo_dir))
        topics = [t.strip() for t in args.topics.split(",")]
        json.dump(describe(GitRepo(args.repo_dir), name, topics, args.owner, None,
                           args.branch, {"true": True, "false": False}.get(args.private)),
                  sys.stdout, indent=1)
        sys.stdout.write("\n")
    elif args.command == "summary":
        with open(args.file, encoding="utf-8") as handle:
            print(summary(json.load(handle)))
    elif args.command == "merge":
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(merge(args.pairs), handle, indent=1, sort_keys=True)
    else:
        upload(args.file)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
