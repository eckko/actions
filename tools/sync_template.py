#!/usr/bin/env python3
"""Make a book repo's non-data files match the template.

Usage:
  sync_template.py TARGET TEMPLATE [--keep PATH ...] [--keep-value PATH:KEY ...]
                   [--dry-run] [--report FILE]

TARGET is a checkout of the book repo and TEMPLATE a checkout of the template.

  - Files in TARGET that are not data and are not in TEMPLATE are deleted.
  - Files in TEMPLATE that are not data are copied over TARGET (added, or
    replaced when the content differs).
  - Data paths are never deleted, replaced or created, even when the template
    has a file at the same path (for example a sample questions.json).
  - The top-level .git folder is never touched.

Data paths: questions.json, references, media, images, data, book-structure,
docs, CLAUDE.md and .itemrc (the book's own item UI version). --keep adds more; it cannot remove any of these.

--keep-value PATH:KEY (repeatable) is for a file that is replaced but has a
"KEY: value" line that belongs to the book, such as BOOK_EPUB in
.github/workflows/publish-to-subject.yml. The value in TARGET is carried into
the template's copy of the file (TEMPLATE is changed in place, so use a
throwaway checkout) before the comparison, so everything else in the file is
updated and that line keeps the book's own value.
"""

import argparse
import filecmp
import json
import os
import re
import shutil
import sys

DATA_PATHS = [
    "questions.json",
    "references",
    "media",
    "images",
    "data",
    "book-structure",
    "docs",
    "CLAUDE.md",
    ".itemrc",
]
LIST_LIMIT = 100  # entries listed per group in the report


def clean_keep(paths):
    """Data paths as clean relative names; refuses anything that could point
    outside the repo."""
    cleaned = []
    for path in paths:
        name = path.strip().strip("/")
        parts = name.split("/")
        if (not name or path.startswith("/") or ".." in parts
                or "." in parts or ".git" in parts[:1]):
            raise ValueError(f"not a safe repo-relative path: {path!r}")
        cleaned.append(name)
    return cleaned


def is_kept(rel, keep):
    """True when rel is a data path or lies inside one."""
    return any(rel == k or rel.startswith(k + "/") for k in keep)


def carry_values(target, template, specs):
    """Copy the value of each KEY line from TARGET's file into TEMPLATE's
    copy of it. specs are "PATH:KEY" strings. Returns the notes to print.
    Nothing happens for a file or a key that is missing on either side."""
    notes = []
    for spec in specs:
        path, _, key = spec.rpartition(":")
        if not path or not re.fullmatch(r"[A-Za-z0-9_]+", key):
            raise ValueError(f"expected PATH:KEY, got {spec!r}")
        old_file = os.path.join(target, path)
        new_file = os.path.join(template, path)
        if not (os.path.isfile(old_file) and os.path.isfile(new_file)):
            continue
        line = re.compile(r"^(\s*" + key + r":[ \t]*)(.*)$", re.MULTILINE)
        with open(old_file, encoding="utf-8") as handle:
            old = line.search(handle.read())
        with open(new_file, encoding="utf-8") as handle:
            text = handle.read()
        if not old or not line.search(text):
            continue
        text = line.sub(lambda m: m.group(1) + old.group(2), text, count=1)
        with open(new_file, "w", encoding="utf-8") as handle:
            handle.write(text)
        notes.append(f"kept value: {path} {key}: {old.group(2)}")
    return notes


def list_files(root):
    """{relative path: full path} for every file and symlink under root,
    skipping the top-level .git folder. A symlink to a folder counts as a
    file."""
    found = {}
    for current, dirs, files in os.walk(root):
        rel_dir = os.path.relpath(current, root)
        if rel_dir == ".":
            rel_dir = ""
            dirs[:] = [d for d in dirs if d != ".git"]
        for d in list(dirs):
            if os.path.islink(os.path.join(current, d)):
                dirs.remove(d)
                files.append(d)
        for name in files:
            rel = (rel_dir + "/" + name).lstrip("/")
            found[rel] = os.path.join(current, name)
    return found


def same(first, second):
    """True when two files (or two symlinks) are identical."""
    if os.path.islink(first) or os.path.islink(second):
        return (os.path.islink(first) and os.path.islink(second)
                and os.readlink(first) == os.readlink(second))
    return filecmp.cmp(first, second, shallow=False)


def make_plan(target, template, keep):
    """(added, changed, deleted) relative paths, each sorted."""
    mine = list_files(target)
    theirs = list_files(template)
    added, changed, deleted = [], [], []
    for rel in sorted(theirs):
        if is_kept(rel, keep):
            continue
        if rel not in mine:
            added.append(rel)
        elif not same(mine[rel], theirs[rel]):
            changed.append(rel)
    for rel in sorted(mine):
        if not is_kept(rel, keep) and rel not in theirs:
            deleted.append(rel)
    return added, changed, deleted


def remove_empty_folders(target, keep):
    """Delete folders left empty by the deletions (never data folders)."""
    for current, _dirs, _files in os.walk(target, topdown=False):
        rel = os.path.relpath(current, target)
        if rel == "." or rel.split(os.sep)[0] == ".git":
            continue
        if is_kept(rel.replace(os.sep, "/"), keep):
            continue
        if not os.listdir(current):
            os.rmdir(current)


def apply_plan(target, template, plan, keep):
    """Do the deletions first, then the copies."""
    added, changed, deleted = plan
    for rel in deleted:
        os.remove(os.path.join(target, rel))
    remove_empty_folders(target, keep)
    for rel in added + changed:
        source = os.path.join(template, rel)
        destination = os.path.join(target, rel)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        if os.path.lexists(destination):
            os.remove(destination)
        shutil.copy2(source, destination, follow_symlinks=False)


VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+){0,2}$")


def itemrc_value(target, template):
    """What a book without .itemrc should get, and where it comes from.

    An older book keeps its item UI version as "templateVersion" in
    book.json (which this sync deletes), so that pin is carried over. A
    book with no usable pin gets the template's own .itemrc.

    @return: (version text, source text), or None when the book has .itemrc
    """
    if os.path.exists(os.path.join(target, ".itemrc")):
        return None
    try:
        with open(os.path.join(target, "book.json"), encoding="utf-8") as f:
            pinned = str(json.load(f).get("templateVersion", "")).strip()
        pinned = pinned[1:] if pinned[:1] in ("v", "V") else pinned
        if VERSION_RE.match(pinned):
            return pinned, "book.json templateVersion"
    except (OSError, ValueError, AttributeError):
        pass
    try:
        with open(os.path.join(template, ".itemrc"), encoding="utf-8") as f:
            value = f.read().strip()
    except OSError:
        return None
    return (value, "template default") if VERSION_RE.match(value) else None


def write_report(path, plan, keep, itemrc=None):
    """A markdown summary, used as the pull request description."""
    added, changed, deleted = plan
    lines = [
        "Brings this repo's non-data files in line with the template.",
        "",
        "Never touched: " + ", ".join(f"`{k}`" for k in keep) + ".",
        "",
        f"**{len(added)}** added, **{len(changed)}** replaced, "
        f"**{len(deleted)}** deleted.",
    ]
    if itemrc:
        lines += ["", f"`.itemrc` is created with `{itemrc[0]}` "
                      f"({itemrc[1]})."]
    for title, items in (("Deleted", deleted), ("Replaced", changed),
                         ("Added", added)):
        if not items:
            continue
        lines += ["", f"### {title} ({len(items)})", ""]
        lines += [f"- `{item}`" for item in items[:LIST_LIMIT]]
        if len(items) > LIST_LIMIT:
            lines.append(f"- ... and {len(items) - LIST_LIMIT} more")
    with open(path, "w", encoding="utf-8") as report:
        report.write("\n".join(lines) + "\n")


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("target", help="checkout of the book repo")
    parser.add_argument("template", help="checkout of the template")
    parser.add_argument("--keep", action="append", default=[],
                        help="extra data path to leave alone (repeatable)")
    parser.add_argument("--keep-value", action="append", default=[],
                        metavar="PATH:KEY",
                        help="carry this book's value of KEY in PATH into "
                             "the template's file (repeatable)")
    parser.add_argument("--dry-run", action="store_true",
                        help="show the plan and change nothing")
    parser.add_argument("--report", help="write a markdown summary here")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    target = os.path.abspath(args.target)
    template = os.path.abspath(args.template)
    if not os.path.isdir(os.path.join(target, ".git")):
        sys.exit(f"{target} is not a git checkout (no .git folder).")
    if not os.path.isdir(template):
        sys.exit(f"{template} is not a folder.")
    if os.path.realpath(target) == os.path.realpath(template):
        sys.exit("TARGET and TEMPLATE are the same folder.")
    try:
        keep = clean_keep(DATA_PATHS + args.keep)
    except ValueError as error:
        sys.exit(str(error))

    try:
        notes = carry_values(target, template, args.keep_value)
    except ValueError as error:
        sys.exit(str(error))
    plan = make_plan(target, template, keep)
    itemrc = itemrc_value(target, template)
    if args.report:
        write_report(args.report, plan, keep, itemrc)
    if not args.dry_run:
        apply_plan(target, template, plan, keep)
        if itemrc:
            with open(os.path.join(target, ".itemrc"), "w",
                      encoding="utf-8") as f:
                f.write(itemrc[0] + "\n")
    if itemrc:
        print(f".itemrc: {itemrc[0]} ({itemrc[1]})")
    added, changed, deleted = plan
    for note in notes:
        print(note)
    for label, items in (("delete", deleted), ("replace", changed),
                         ("add", added)):
        for item in items:
            print(f"{label}: {item}")
    print(f"added={len(added)} changed={len(changed)} deleted={len(deleted)}"
          + (" (dry run, nothing changed)" if args.dry_run else ""))


if __name__ == "__main__":
    main()
