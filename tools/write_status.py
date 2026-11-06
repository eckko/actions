#!/usr/bin/env python3
"""Write the automatic book checks to Firestore (bookStatus/<repo>).

  write_status.py STATUS_JSON BUILD

STATUS_JSON is the output of `book_status.py merge`. The service account is
read from the FIREBASE_SERVICE_ACCOUNT environment variable (the JSON text).
Only the "auto", "build" and "checkedAt" fields are written (merge), so the
sign-offs the admin made in the page are never touched. A repo that is no
longer listed keeps its old document.
"""

import json
import os
import sys


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    path, build = argv
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "")
    if not raw.strip():
        sys.exit("FIREBASE_SERVICE_ACCOUNT is not set.")
    import firebase_admin
    from firebase_admin import credentials, firestore

    firebase_admin.initialize_app(credentials.Certificate(json.loads(raw)))
    db = firestore.client()
    with open(path, encoding="utf-8") as handle:
        books = json.load(handle)
    for repo, auto in sorted(books.items()):
        db.collection("bookStatus").document(repo).set(
            {"auto": auto, "build": build, "repo": repo,
             "checkedAt": firestore.SERVER_TIMESTAMP}, merge=True)
        print("wrote bookStatus/" + repo)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
