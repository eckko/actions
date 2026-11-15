#!/usr/bin/env python3
"""The repo name of a book, made from its title.

Usage: book_slug.py TITLE     prints the repo name, exits with an error when
                              the title gives an empty one

The rule (the app's site/js/slug.js in eckko/library does the same, so the
Create book sheet can show the name before anything is sent):
  1. lower case, accents dropped (a letter that has no plain form is dropped)
  2. spaces and underscores become hyphens
  3. every other character that is not a letter, a digit or a hyphen is removed
  4. repeated hyphens become one, none at the start or the end
"Thinking, Fast and Slow" gives thinking-fast-and-slow, "Deep_Work" gives
deep-work, "Rock-n-Roll" gives rock-n-roll (a typed hyphen is kept).
"""

import re
import sys
import unicodedata

MAX_LENGTH = 100


def slug(title):
    """@param title: the book's display title
    @return: the repo name, "" when the title has no letter or digit"""
    plain = unicodedata.normalize("NFKD", title or "")
    plain = plain.encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"[\s_]+", "-", plain)
    plain = re.sub(r"[^a-z0-9-]", "", plain)
    return re.sub(r"-+", "-", plain).strip("-")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        sys.exit("usage: book_slug.py TITLE")
    name = slug(argv[0])
    if not name:
        sys.exit("The title '%s' gives an empty repo name (it needs at least "
                 "one letter or digit)." % argv[0])
    if len(name) > MAX_LENGTH:
        sys.exit("The repo name '%s' is longer than %d characters."
                 % (name, MAX_LENGTH))
    print(name)


if __name__ == "__main__":
    main()
