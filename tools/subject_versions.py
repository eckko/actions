#!/usr/bin/env python3
"""Version helpers for the Update subject workflow.

  subject_versions.py normalise VALUE EXACT
      EXACT is "true" or "false". Prints VALUE without a leading "v" when EXACT
      is true (3.1.12 stays 3.1.12), or its major part when false (3.1.12 -> 3).

  subject_versions.py itemrc CURRENT TAG
      Prints what a book's .itemrc should hold so that it loads TAG or newer:
      nothing when CURRENT already does (a major equal to TAG's, or an exact
      or minor pin at or above TAG), else TAG. Used by Plain media.

  subject_versions.py resolve VALUE
      Reads tag names on stdin, one per line. Prints the exact X.Y.Z tag to use
      for VALUE: VALUE itself when it is a full X.Y.Z (it must exist), else the
      newest tag whose major matches. Tags may carry a leading "v".

"""

import argparse
import json
import re
import sys

VERSION = re.compile(r"^[0-9]+(\.[0-9]+){0,2}$")
EXACT = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


def clean(value):
    value = value.strip()
    if value[:1] in ("v", "V"):
        value = value[1:]
    if not VERSION.match(value):
        sys.exit(f"'{value}' is not a version (expected 3, 3.1 or 3.1.12).")
    return value


def normalise(value, exact):
    value = clean(value)
    return value if exact else value.split(".")[0]


def key(tag):
    return tuple(int(part) for part in tag.split("."))


def resolve(value, tags):
    value = clean(value)
    found = sorted({clean(t) for t in tags if EXACT.match(t.strip().lstrip("vV"))},
                   key=key)
    if EXACT.match(value):
        if value not in found:
            sys.exit(f"Tag {value} does not exist in the template.")
        return value
    prefix = value.split(".")
    matches = [t for t in found if t.split(".")[:len(prefix)] == prefix]
    if not matches:
        sys.exit(f"The template has no tag matching '{value}'.")
    return matches[-1]


def itemrc_for(current, tag):
    """The .itemrc value that loads TAG (X.Y.Z) or newer, or "" to keep CURRENT.

    A major alone follows the newest tag of that major, so it is kept when it
    equals TAG's major. A minor or exact pin is kept when it is at or above
    TAG for the parts it names. Anything lower (or another major) becomes TAG.
    """
    current, tag = clean(current), clean(tag)
    if not EXACT.match(tag):
        sys.exit(f"'{tag}' is not an exact tag (expected 3.1.12).")
    have = [int(p) for p in current.split(".")]
    want = [int(p) for p in tag.split(".")]
    if len(have) == 1:
        return "" if have[0] == want[0] else tag
    if have[0] != want[0]:
        return tag
    return "" if have >= want[:len(have)] else tag


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("normalise")
    p.add_argument("value")
    p.add_argument("exact", choices=["true", "false"])
    p = sub.add_parser("resolve")
    p.add_argument("value")
    p = sub.add_parser("itemrc")
    p.add_argument("current")
    p.add_argument("tag")
    args = parser.parse_args(argv)

    if args.cmd == "normalise":
        print(normalise(args.value, args.exact == "true"))
    elif args.cmd == "resolve":
        print(resolve(args.value, sys.stdin.read().split()))
    elif args.cmd == "itemrc":
        print(itemrc_for(args.current, args.tag))


if __name__ == "__main__":
    main()
