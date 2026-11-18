#!/usr/bin/env python3
"""Compare a book repo's GitHub settings with the standard.

Usage:
  book_settings.py verify --repo REPO.json --topics book
      [--immutable IMMUTABLE.json] [--protection PROTECTION.json]
      [--secrets SECRETS.json] [--variables VARIABLES.json]
      [--branches "main"] [--branch DEFAULT_BRANCH] --report FILE [--json FILE]

Every input is the JSON that the GitHub REST API returned:
  REPO.json        GET /repos/{owner}/{repo}
  IMMUTABLE.json   GET /repos/{owner}/{repo}/immutable-releases
  PROTECTION.json  GET /repos/{owner}/{repo}/branches/{default branch}/protection
                   (leave the option out, or pass a file holding {"message": ...},
                   when there is no rule)
  SECRETS.json     GET /repos/{owner}/{repo}/actions/secrets
  VARIABLES.json   GET /repos/{owner}/{repo}/actions/variables

Writes a markdown table: setting, wanted, now, ok. Exit 1 when any row is not ok.
--protection-warn-only: protection rows that are wrong become ⚠️ rows that are ok.
--protection-unavailable: GitHub Free cannot protect branches of a private repo;
the protection rows are replaced by one warning row (⚠️) that is ok.

MANUAL is a static FYI list of settings GitHub does not let a script read or change.
"""

import argparse
import json
import sys
from pathlib import Path

# GitHub's API has no field for these, so they are not checked. The report only
# carries them as a static FYI note (no warning, never fails).
MANUAL = [
    ("Auto-close issues with merged linked pull requests = on",
     "Settings > General > Pull Requests. GitHub's API has no field for it."),
    ("Home page sidebar: Releases on, Deployments off, Packages off",
     "Repo home > the gear next to About > 'Include in the home page'. "
     "GitHub's API has no field for it."),
]


def load(path):
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None


def flag(value):
    return "on" if value else "off"


def rows_for(repo, topics, immutable=None, protection=None, secrets=None,
             variables=None, branches=None, protection_unavailable=False,
             protection_warn_only=False, branch=None):
    rows = []
    branch = branch or "main"

    def add(name, wanted, now, ok=None):
        rows.append({"setting": name, "wanted": wanted, "now": now,
                     "ok": (wanted == now) if ok is None else ok})

    repo = repo or {}
    add("Private", "yes", "yes" if repo.get("private") else "NO (public)")
    # Work happens on the default branch, whatever it is called.
    add("Default branch", "used as it is", repo.get("default_branch") or "?", True)
    if branches is not None:
        # Extra branches are a warning, never a failure.
        rows.append({"setting": "Branches", "wanted": "only the default branch",
                     "now": ", ".join(branches) or "?",
                     "ok": True, **({"warn": True} if len(branches) > 1 else {})})
    for key, label, wanted in (
        ("allow_merge_commit", "Allow merge commits", True),
        ("allow_squash_merge", "Allow squash merging", False),
        ("allow_rebase_merge", "Allow rebase merging", False),
        ("allow_update_branch", "Always suggest updating pull request branches", True),
        ("delete_branch_on_merge", "Automatically delete head branches", True),
        ("allow_auto_merge", "Allow auto-merge", False),
    ):
        add(label, flag(wanted), flag(repo.get(key)))
    add("Description", "empty", repo.get("description") or "empty",
        not repo.get("description"))
    add("Website", "empty", repo.get("homepage") or "empty", not repo.get("homepage"))
    if immutable is not None:
        add("Release immutability", "on", flag(immutable.get("enabled")))
    # Only the listed topics (normally just "book") must be present. Any other
    # topic, the subject included, is dynamic: it is shown but never checked.
    have = sorted(repo.get("topics") or [])
    want = sorted(set(topics))
    add("Topics", "has " + " ".join(want) + " (others not checked)",
        " ".join(have) or "none", all(t in have for t in want))
    if secrets is not None:
        names = sorted(s.get("name", "?") for s in secrets.get("secrets", []))
        add("Actions secrets", "none", ", ".join(names) or "none", not names)
    if variables is not None:
        names = sorted(v.get("name", "?") for v in variables.get("variables", []))
        add("Actions variables", "none", ", ".join(names) or "none", not names)
    if protection_unavailable:
        rows.append({"setting": f"Branch protection on {branch}", "wanted": "classic rule",
                     "now": "not available: GitHub Free cannot protect branches of a "
                            "private repo (needs Pro, or a public repo)",
                     "ok": True, "warn": True})
    else:
        found = protection_rows(protection, branch)
        if protection_warn_only:
            for row in found:
                if not row["ok"]:
                    row["ok"], row["warn"] = True, True
        rows += found
    return rows


def protection_rows(protection, branch="main"):
    rows = []
    if not protection or "url" not in protection:
        rows.append({"setting": f"Branch protection on {branch}", "wanted": "classic rule",
                     "now": "none", "ok": False})
        return rows
    reviews = protection.get("required_pull_request_reviews")
    approvals = (reviews or {}).get("required_approving_review_count", 0)

    def add(name, wanted, now, ok):
        rows.append({"setting": "Protection: " + name, "wanted": wanted, "now": now, "ok": ok})
    add("require a pull request", "on", flag(reviews is not None), reviews is not None)
    add("require approvals", "off", flag(approvals), not approvals)
    enforce = (protection.get("enforce_admins") or {}).get("enabled")
    add("do not allow bypassing", "on", flag(enforce), bool(enforce))
    force = (protection.get("allow_force_pushes") or {}).get("enabled")
    add("allow force pushes", "off", flag(force), not force)
    deletions = (protection.get("allow_deletions") or {}).get("enabled")
    add("allow deletions", "off", flag(deletions), not deletions)
    return rows


def render(rows, verb="now"):
    lines = ["### Repo settings", "", "| Setting | Wanted | %s | |" % verb.capitalize(),
             "|---|---|---|---|"]
    for r in rows:
        lines.append("| %s | %s | %s | %s |" % (r["setting"], r["wanted"], r["now"],
                                               "⚠️" if r.get("warn") else "✅" if r["ok"] else "❌"))
    lines += ["", "### FYI: not checked (GitHub's API cannot read these), set once by hand per repo", ""]
    lines += ["- **%s**: %s" % item for item in MANUAL]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--repo", required=True)
    v.add_argument("--topics", required=True)
    v.add_argument("--immutable")
    v.add_argument("--protection")
    v.add_argument("--secrets")
    v.add_argument("--variables")
    v.add_argument("--branches")
    v.add_argument("--branch", help="the default branch (protection is checked on it)")
    v.add_argument("--report", required=True)
    v.add_argument("--json")
    v.add_argument("--verb", default="now")
    v.add_argument("--protection-warn-only", action="store_true",
                   help="a missing or weaker branch protection rule is a warning, not a failure")
    v.add_argument("--protection-unavailable", action="store_true",
                   help="the plan does not allow branch protection: show a warning, not a failure")
    args = parser.parse_args(argv)
    branches = args.branches.split() if args.branches is not None else None
    rows = rows_for(load(args.repo), args.topics.split(), load(args.immutable),
                    load(args.protection), load(args.secrets), load(args.variables),
                    branches, args.protection_unavailable, args.protection_warn_only,
                    args.branch)
    text = render(rows, args.verb)
    Path(args.report).write_text(text, encoding="utf8")
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1))
    print(text)
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
