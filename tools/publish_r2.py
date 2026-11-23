#!/usr/bin/env python3
"""Publish one built book to the private R2 bucket behind the one-ui Worker.

    publish_r2.py check   --repo NAME --commit SHA --tool-tag TAG [--force]
    publish_r2.py publish --repo NAME --built DIR --book DIR --commit SHA
                          --tool-tag TAG [--subject-tag T]... [--author A]
                          [--dry-run] [--no-ping]

Both need --library DIR (or LIBRARY_DIR): a checkout of eckko/library, whose
tools/site/opaque.py, build_pool.py and split_questions.py do the sealing,
the plain-file check and the question split. The tool tag is any string that
changes when those tools or the book build change (the workflow uses the
library's tools/ tree id). The library key
is read from LIBRARY_KEY (64 hex or base64).

NAME is the book repo's name. The book repo holds data only: this tool keeps
the book's permanent id and its last published state in the bucket, in a
sealed object under state/ whose key is an HMAC of the repo name. The Worker
never serves state/.

check prints "skip=true" when the repo's commit and the tool tag match the
last publish, else "skip=false" (and always false with --force).

publish decrypts the built book (tools/book_build/build_book.py of the library)
and stores each file again as RQE1 under

    p/<book id>/<the file's own name>      e.g. p/<id>/data/ch/c01.enc

so the reader keeps asking for data/manifest.enc, media/<id>.enc and
quiz/... under one base address. A big question bank is cut into
quiz/q/<unit>.enc and quiz/parts.enc lists them. A book built with --pdf also
has pdf/index.enc and pdf/c000.enc ... (and notespdf/ the same way for --notes-pdf; stored as they are, not compressed:
a PDF already is). cover.enc (a small webp,
needs Pillow; made from the book repo's images/cover.png, .jpg, .jpeg or .webp,
else from the cover image inside the book file) and card.enc (title, author, tags, counts) sit at the top.

A file is uploaded only when its content id (opaque.file_id) differs from
the object's metadata "ph". Order: chapters, pictures and quiz files, then
data/manifest.enc, cover.enc, card.enc last, so the Worker never lists a
half-uploaded book. Objects of the book that the new set does not name are
deleted. State is written last, so a failed run is simply run again.

Nothing here prints a title, a file name or a key: counts only.
Environment: R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY,
R2_BUCKET and, for the ping, WORKER_URL.
"""

import argparse
import hashlib
import hmac
import io
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PREFIX = "p/"
STATE_PREFIX = "state/"
PARTS_PATH = "quiz/parts.enc"
MANIFEST_PATH = "data/manifest.enc"
COVER_PATH = "cover.enc"
CARD_PATH = "card.enc"
COVER_SIZE = (200, 300)
COVER_NAMES = ("cover.png", "cover.jpg", "cover.jpeg", "cover.webp")
FOLDERS = ("data", "media", "quiz", "pdf", "notespdf")
TEXT_FILES = ("data/", "quiz/")
NOT_FOUND = ("404", "NoSuchKey", "NotFound")
ITEM = {}      # the library's tool modules, filled in by use_library()


class PublishError(Exception):
    """A problem that stops the publish; the message names no book."""


def use_library(root):
    """Make the library's opaque, build_pool and split_questions importable.

    @param root: a checkout of eckko/library
    """
    for sub in ("tools/site", "tools"):
        folder = str(Path(root) / sub)
        if folder not in sys.path:
            sys.path.insert(0, folder)
    import build_pool
    import opaque
    import split_questions
    ITEM.update(build_pool=build_pool, opaque=opaque,
                split_questions=split_questions)


def is_missing(error):
    """True when an S3 error means the object does not exist."""
    code = str(getattr(error, "response", {}).get("Error", {}).get("Code"))
    return code in NOT_FOUND


def state_key(key, repo):
    """The bucket key of a book's state object (names nothing).

    @param key: the 32-byte library key
    @param repo: the book repo's name
    """
    name_key = ITEM["opaque"].subkey(key, "names")
    digest = hmac.new(name_key, ("state\0" + repo).encode("utf-8"),
                      hashlib.sha256).hexdigest()[:32]
    return STATE_PREFIX + digest + ".enc"


def read_state(client, bucket, key, repo):
    """The book's stored state, or None when it was never published."""
    try:
        got = client.get_object(Bucket=bucket, Key=state_key(key, repo))
    except Exception as error:
        if is_missing(error):
            return None
        raise
    return json.loads(ITEM["opaque"].unseal(key, got["Body"].read()))


def write_state(client, bucket, key, repo, state, create_only=False):
    """Store the state; with create_only an existing object is kept.

    @return: True when the object was written
    """
    body = ITEM["opaque"].seal(
        key, json.dumps(state, sort_keys=True).encode("utf-8"), True)
    args = dict(Bucket=bucket, Key=state_key(key, repo), Body=body,
                ContentType="application/octet-stream")
    if create_only:
        args["IfNoneMatch"] = "*"
    try:
        client.put_object(**args)
    except Exception as error:
        code = str(getattr(error, "response", {}).get("Error", {})
                   .get("Code"))
        if create_only and code in ("412", "PreconditionFailed"):
            return False
        raise
    return True


def claim_id(client, bucket, key, repo):
    """The book's permanent 32-hex id; made on the first publish.

    @return: the id
    """
    state = read_state(client, bucket, key, repo)
    if state and state.get("id"):
        return state["id"]
    made = {"id": secrets.token_hex(16)}
    if write_state(client, bucket, key, repo, made, create_only=True):
        return made["id"]
    return read_state(client, bucket, key, repo)["id"]


def should_skip(client, bucket, key, repo, commit, tool_tag, force=False):
    """True when the last publish used this commit and this tool tag."""
    if force:
        return False
    state = read_state(client, bucket, key, repo) or {}
    return (state.get("commit") == commit
            and state.get("tool_tag") == tool_tag)


def collect_files(built, key):
    """Every encrypted file of the built book, decrypted.

    @param built: the folder build_book.py wrote
    @param key: the 32-byte key
    @return: dict {path inside the book: (plain bytes, compress)}
    @raise PublishError: a plain file, or a file the key cannot open
    """
    pool = ITEM["build_pool"]
    built = Path(built)
    files = {}
    for folder in FOLDERS:
        for path in sorted((built / folder).rglob("*")):
            if not path.is_file():
                continue
            own = path.relative_to(built).as_posix()
            if path.suffix != ".enc":
                raise PublishError("a plain file in %s/ (refused)" % folder)
            try:
                plain = pool.read_plain(key, path, pool.picture_id(own))
            except Exception:
                raise PublishError(
                    "a file in %s/ cannot be opened with the key" % folder)
            files[own] = (plain, own.startswith(TEXT_FILES))
    return files


def split_bank(files):
    """Cut a big question bank into per-unit files, as build_pool does.

    @param files: the dict from collect_files (changed in place)
    @return: the part paths in book order ([] when the bank is one file)
    """
    entry = files.get("quiz/questions.enc")
    if not entry:
        return []
    split = ITEM["split_questions"]
    parts = split.chunks(json.loads(entry[0]))
    if not parts:
        return []
    del files["quiz/questions.enc"]
    for path, body in parts:
        files[path] = (split.dump(body), True)
    names = [path for path, _ in parts]
    files[PARTS_PATH] = (json.dumps(names).encode("utf-8"), True)
    return names


def question_count(files, part_names):
    """How many questions the book has."""
    total = 0
    for path in part_names or ["quiz/questions.enc"]:
        if path in files:
            total += len(json.loads(files[path][0]).get("questions", []))
    return total


def knowledge_count(files):
    """How many knowledge chunks the book has (0 when it has none)."""
    entry = files.get("data/knowledge.enc")
    if not entry:
        return 0
    try:
        return len(json.loads(entry[0]).get("chunks", []))
    except ValueError:
        return 0


def find_cover_file(book_dir):
    """The book repo's own cover image, images/cover.<ext>, or None.

    @param book_dir: the book repo checkout, or None
    @return: Path of the first of COVER_NAMES that is a file (letter case ignored), or None
    """
    if not book_dir:
        return None
    images = os.path.join(book_dir, "images")
    if not os.path.isdir(images):
        return None
    actual = {n.lower(): n for n in os.listdir(images)
              if os.path.isfile(os.path.join(images, n))}
    for name in COVER_NAMES:  # matched in any letter case: cover.JPG counts
        if name in actual:
            return os.path.join(images, actual[name])
    return None


def to_webp(data):
    """A small webp of an image, as bytes.

    @raise ImportError: Pillow is not installed
    @raise Exception: the bytes are not an image Pillow can read
    """
    from PIL import Image
    image = Image.open(io.BytesIO(data)).convert("RGB")
    image.thumbnail(COVER_SIZE)
    out = io.BytesIO()
    image.save(out, "WEBP", quality=80)
    return out.getvalue()


def make_cover(files, book_dir=None):
    """A small webp of the book's cover, or None.

    The book repo's images/cover.png (or .jpg, .jpeg, .webp) wins. Without it,
    or when it cannot be read, the cover image inside the book file is used
    (the manifest's book.cover).

    @return: webp bytes, or None (no cover, or Pillow is not installed)
    """
    own = find_cover_file(book_dir)
    if own:
        try:
            with open(own, "rb") as handle:
                return to_webp(handle.read())
        except ImportError:
            print("Pillow is not installed: no cover published")
            return None
        except Exception as error:  # an unreadable image falls back
            print("images/%s cannot be read (%s); using the book's own cover"
                  % (os.path.basename(own), error))
    manifest = files.get(MANIFEST_PATH)
    if not manifest:
        return None
    cover = json.loads(manifest[0]).get("book", {}).get("cover")
    if not cover:
        return None
    source = files.get("media/" + cover.replace("/", "_") + ".enc")
    if not source:
        return None
    try:
        return to_webp(source[0])
    except ImportError:
        print("Pillow is not installed: no cover published")
        return None


def new_card(files, built, book, tags, author, part_names, added, repo=""):
    """The card's content: what the home page shows about the book.

    @param files: the dict from collect_files
    @param built: the built book folder
    @param book: the book repo checkout
    @param tags: subject tags
    @param author: the author, "" to read it from questions.json
    @param part_names: the question part paths
    @param added: unix time the book was first published
    @param repo: the book repo's name; the app needs it to update or refresh
        the book (the card is encrypted, so the name is not public)
    @return: dict (the "v" version is filled in by the caller)
    """
    info = json.loads((Path(built) / "book.json").read_text("utf-8"))
    chapters = sum(1 for path in files if path.startswith("data/ch/"))
    bank = Path(book) / "questions.json"
    if not author and bank.is_file():
        author = json.loads(bank.read_text("utf-8")).get("author", "")
    # a book repo with only an EPUB has no questions.json: the build took
    # the author from the EPUB (or book-structure/book.json) and says so here
    author = author or info.get("author", "")
    # add-structure's book.json holds the real title and authors; use it
    # when the question bank has none (a book with no questions yet).
    title = info.get("title", "")
    details = Path(book) / "book-structure" / "book.json"
    if details.is_file() and not (title and author):
        try:
            found = json.loads(details.read_text("utf-8"))
        except ValueError:
            found = {}
        title = title or found.get("title", "")
        author = author or ", ".join(found.get("authors") or [])
    return {"t": title, "a": author, "tags": list(tags),
            "ch": chapters, "q": question_count(files, part_names),
            "kn": knowledge_count(files),
            "added": added, "views": sorted(info.get("views", {})),
            "repo": repo}


def stored_meta(client, bucket, key):
    """The metadata "ph" of an object, or None when it does not exist."""
    try:
        head = client.head_object(Bucket=bucket, Key=key)
    except Exception as error:
        if is_missing(error):
            return None
        raise
    return head.get("Metadata", {}).get("ph", "")


def first_added(client, bucket, base, key):
    """When the book was first published, from the stored card, or now."""
    try:
        got = client.get_object(Bucket=bucket, Key=base + CARD_PATH)
        card = json.loads(ITEM["opaque"].unseal(key, got["Body"].read()))
        return int(card.get("added", time.time()))
    except Exception:
        return int(time.time())


def list_keys(client, bucket, base):
    """Every object key under base."""
    keys, token = [], None
    while True:
        args = {"Bucket": bucket, "Prefix": base}
        if token:
            args["ContinuationToken"] = token
        page = client.list_objects_v2(**args)
        keys += [item["Key"] for item in page.get("Contents", [])]
        if not page.get("IsTruncated"):
            return keys
        token = page["NextContinuationToken"]


def upload_order(paths):
    """Paths in upload order: the manifest, cover and card come last."""
    last = {MANIFEST_PATH: 1, COVER_PATH: 2, CARD_PATH: 3}
    return sorted(paths, key=lambda path: (last.get(path, 0), path))


def publish(client, bucket, built, book, key, book_id, tags=(),
            author="", dry_run=False, repo=""):
    """Upload the changed files of one book and delete its orphans.

    @return: dict of counts {"uploaded", "unchanged", "deleted", "files"}
    """
    opaque = ITEM["opaque"]
    files = collect_files(built, key)
    part_names = split_bank(files)
    name_key = opaque.subkey(key, "names")
    base = PREFIX + book_id + "/"
    cover = make_cover(files, book)
    if cover:
        files[COVER_PATH] = (cover, False)
    ids = {path: opaque.file_id(name_key, book_id, path,
                                1 if compress else 0, plain)
           for path, (plain, compress) in files.items()}
    version = hashlib.sha256("".join(
        ids[path] for path in sorted(ids)).encode()).hexdigest()[:16]
    added = first_added(client, bucket, base, key)
    card = new_card(files, built, book, tags, author, part_names, added,
                    repo)
    card["v"] = version
    card_bytes = json.dumps(card, ensure_ascii=False, sort_keys=True,
                            separators=(",", ":")).encode("utf-8")
    files[CARD_PATH] = (card_bytes, True)
    ids[CARD_PATH] = opaque.file_id(name_key, book_id, CARD_PATH, 1,
                                    card_bytes)
    counts = {"uploaded": 0, "unchanged": 0, "deleted": 0,
              "files": len(files)}
    for path in upload_order(files):
        if stored_meta(client, bucket, base + path) == ids[path]:
            counts["unchanged"] += 1
            continue
        counts["uploaded"] += 1
        if dry_run:
            continue
        plain, compress = files[path]
        client.put_object(
            Bucket=bucket, Key=base + path,
            Body=opaque.seal(key, plain, compress),
            ContentType="application/octet-stream",
            Metadata={"ph": ids[path]})
    wanted = {base + path for path in files}
    for stale in sorted(set(list_keys(client, bucket, base)) - wanted):
        counts["deleted"] += 1
        if not dry_run:
            client.delete_object(Bucket=bucket, Key=stale)
    return counts


def ping(worker_url):
    """Ask the Worker to rebuild index.json now; never stops the publish.

    @return: a short text for the log
    """
    try:
        # Cloudflare rejects urllib's default agent (error 1010), so
        # the request names itself.
        request = urllib.request.Request(
            worker_url.rstrip("/") + "/ping", method="POST", data=b"",
            headers={"User-Agent": "eckko-actions-refresh/1"})
        with urllib.request.urlopen(request, timeout=20) as reply:
            return "ping %d" % reply.status
    except urllib.error.HTTPError as error:
        return "ping failed (HTTP %d); the cron rebuilds within 15 minutes" \
            % error.code
    except Exception as error:
        return "ping failed (%s); the cron rebuilds within 15 minutes" % (
            type(error).__name__)


def make_client():
    """The S3 client for R2, from the environment."""
    import boto3
    account = os.environ["R2_ACCOUNT_ID"]
    return boto3.client(
        "s3", endpoint_url="https://%s.r2.cloudflarestorage.com" % account,
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto")


def parse_args(argv):
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("mode", choices=("check", "publish"))
    parser.add_argument("--library", default=os.environ.get("LIBRARY_DIR"))
    parser.add_argument("--repo", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tool-tag", required=True)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--built")
    parser.add_argument("--book")
    parser.add_argument("--subject-tag", action="append", default=[])
    parser.add_argument("--author", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-ping", action="store_true")
    return parser.parse_args(argv)


def main(argv=None, client=None):
    """Command line entry; returns the exit code."""
    args = parse_args(argv)
    if not args.library:
        sys.exit("give --library DIR (or set LIBRARY_DIR)")
    use_library(args.library)
    text = os.environ.get("LIBRARY_KEY", "")
    if not text.strip():
        sys.exit("set LIBRARY_KEY")
    key = ITEM["opaque"].parse_key(text)
    bucket = os.environ["R2_BUCKET"]
    client = client or make_client()
    if args.mode == "check":
        skip = should_skip(client, bucket, key, args.repo, args.commit,
                           args.tool_tag, args.force)
        print("skip=%s" % ("true" if skip else "false"))
        return 0
    if not args.built or not args.book:
        sys.exit("publish needs --built and --book")
    try:
        book_id = claim_id(client, bucket, key, args.repo)
        counts = publish(client, bucket, args.built, args.book, key,
                         book_id, args.subject_tag, args.author,
                         args.dry_run, args.repo)
    except PublishError as error:
        sys.exit("refused: %s" % error)
    if not args.dry_run:
        write_state(client, bucket, key, args.repo, {
            "id": book_id, "commit": args.commit,
            "tool_tag": args.tool_tag, "at": int(time.time())})
    line = "%s: %d files, uploaded %d, unchanged %d, deleted %d" % (
        "dry run" if args.dry_run else "published", counts["files"],
        counts["uploaded"], counts["unchanged"], counts["deleted"])
    if not args.dry_run and not args.no_ping and os.environ.get("WORKER_URL"):
        line += ", " + ping(os.environ["WORKER_URL"])
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
