#!/usr/bin/env python3
"""Subject input helpers for Create book, Update book and Update subject.

A subject comes from two inputs: a typed name (wins when filled in) and a
dropdown (the fallback). The dropdown starts at "choose", which is rejected.
Whatever is picked must be a subject site: a repo of the owner that has the
topic "subject". So a new subject needs no workflow edit.

  subject_input.py resolve TYPED CHOSEN [--allow-keep]
      Prints the subject name. With --allow-keep, "no change" (typed or
      chosen) prints the single word KEEP.

  subject_input.py verify SUBJECT [--known "a b c"] < repo.json
      repo.json is the GitHub repo object of <owner>/<SUBJECT> (empty or {}
      when it was not found). Exits with an error unless it has the topic
      "subject". --known lists the valid names for the error message.
"""

import argparse
import json
import re
import sys

PLACEHOLDER = "choose"
KEEP = "no change"
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


def resolve(typed, chosen, allow_keep=False, owner=""):
    name = (typed or "").strip()
    if owner and name.lower().startswith(owner.lower() + "/"):
        name = name[len(owner) + 1:]
    name = name.strip().lower()
    if not name:
        name = (chosen or "").strip().lower()
        if name in ("", PLACEHOLDER):
            raise ValueError("No subject given. Type the subject name, or pick one "
                             "from the list (\"choose\" is not a subject).")
    if name == KEEP:
        if allow_keep:
            return "KEEP"
        raise ValueError("\"no change\" only works when updating a book. Give a subject.")
    if name == PLACEHOLDER:
        raise ValueError("\"choose\" is not a subject. Type a name or pick one from the list.")
    if not NAME.match(name):
        raise ValueError(f"'{name}' is not a valid subject name "
                         "(lower case letters, digits, '-', '.', '_').")
    return name


def verify(subject, repo, known=()):
    topics = (repo or {}).get("topics") or []
    if (repo or {}).get("name", "").lower() == subject and "subject" in topics:
        return
    valid = ", ".join(sorted(known)) or "none found"
    if not repo or not repo.get("name"):
        why = f"There is no repo '{subject}' that the token can see."
    else:
        why = f"The repo '{subject}' does not have the topic 'subject'."
    raise ValueError(f"'{subject}' is not a subject site. {why} "
                     f"Valid subjects: {valid}.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("resolve")
    p.add_argument("typed")
    p.add_argument("chosen")
    p.add_argument("--allow-keep", action="store_true")
    p.add_argument("--owner", default="")
    p = sub.add_parser("verify")
    p.add_argument("subject")
    p.add_argument("--known", default="")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "resolve":
            print(resolve(args.typed, args.chosen, args.allow_keep, args.owner))
        else:
            raw = sys.stdin.read().strip()
            verify(args.subject, json.loads(raw) if raw else {}, args.known.split())
    except ValueError as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()
