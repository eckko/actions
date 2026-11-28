#!/usr/bin/env python3
"""Topic input helper for Sweep books.

Sweep books takes one or more GitHub topics. The books are the repos of the
owner that have the topic "book" and any of the given topics, found with the
GitHub search "user:<owner> topic:<topic>". Nothing else is checked: a topic
needs no subject repo and no workflow edit.

  topic_input.py parse TOPICS [--owner OWNER]
      TOPICS is space or comma separated. Prints the clean topics, one line,
      space separated: lower case, no duplicates, "<owner>/" and "#" removed.
      Exits with an error for no topic or an invalid one.
      "all" means every book except the ones with the topic "sanskrit" (the
      sweep does that); it stands alone, so any other topic given with it is dropped.
"""

import argparse
import re
import sys

# GitHub topics: lower case letters, digits and hyphens, at most 50 characters.
TOPIC = re.compile(r"^[a-z0-9][a-z0-9-]{0,49}$")
PLACEHOLDERS = {"choose"}
ALL = "all"


def parse(raw, owner=""):
    topics = []
    for part in re.split(r"[\s,]+", (raw or "").strip()):
        name = part.strip().lstrip("#").lower()
        if owner and name.startswith(owner.lower() + "/"):
            name = name[len(owner) + 1:]
        if not name:
            continue
        if name in PLACEHOLDERS or not TOPIC.match(name):
            raise ValueError(f"'{name}' is not a valid topic (lower case letters, "
                             "digits and '-', at most 50 characters).")
        if name not in topics:
            topics.append(name)
    if ALL in topics:
        return [ALL]
    if not topics:
        raise ValueError("No topic given. Type one or more topics, space or comma separated.")
    return topics


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("parse")
    p.add_argument("topics")
    p.add_argument("--owner", default="")
    args = parser.parse_args(argv)
    try:
        print(" ".join(parse(args.topics, args.owner)))
    except ValueError as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()
