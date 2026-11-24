#!/usr/bin/env python3
"""Tests for tools/publish_r2.py with an in-memory S3 stand-in.
Run: python3 tests/test_publish_r2.py

Needs a checkout of eckko/library: set LIBRARY_DIR, or keep it next to this
repo (../library). The tests are skipped when it is missing."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
CANDIDATES = [os.environ.get("LIBRARY_DIR"), HERE.parent.parent / "library",
              "/home/claude/library"]
LIBRARY = next((Path(c) for c in CANDIDATES
                if c and (Path(c) / "tools/site/opaque.py").is_file()), None)

import publish_r2  # noqa: E402

if LIBRARY:
    publish_r2.use_library(LIBRARY)
    opaque = publish_r2.ITEM["opaque"]

KEY = bytes(range(32))
BUCKET = "books"
REPO = "alpha-repo"


class NotFound(Exception):
    """What boto3 raises for a missing object."""

    response = {"Error": {"Code": "404"}}


class Precondition(Exception):
    """What boto3 raises when If-None-Match fails."""

    response = {"Error": {"Code": "PreconditionFailed"}}


class FakeBody:
    """A response body with read()."""

    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data


class FakeS3:
    """The few S3 calls publish_r2 makes, on a dict."""

    def __init__(self):
        self.store = {}
        self.puts = []

    def head_object(self, Bucket, Key):
        if Key not in self.store:
            raise NotFound()
        return {"Metadata": self.store[Key][1]}

    def get_object(self, Bucket, Key):
        if Key not in self.store:
            raise NotFound()
        return {"Body": FakeBody(self.store[Key][0])}

    def put_object(self, Bucket, Key, Body, ContentType, Metadata=None,
                   IfNoneMatch=None):
        if IfNoneMatch == "*" and Key in self.store:
            raise Precondition()
        self.store[Key] = (Body, Metadata or {})
        self.puts.append(Key)

    def delete_object(self, Bucket, Key):
        del self.store[Key]

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        keys = sorted(k for k in self.store if k.startswith(Prefix))
        return {"Contents": [{"Key": k} for k in keys],
                "IsTruncated": False}


def seal(data, compress=True):
    """One RQE1 file."""
    return opaque.seal(KEY, data, compress)


def make_built(folder, questions=None, chapter=b'{"nodes": []}'):
    """A built book folder (what build_book.py writes)."""
    for part in ("data/ch", "media", "quiz"):
        (folder / part).mkdir(parents=True, exist_ok=True)
    (folder / "book.json").write_text(json.dumps(
        {"id": "alpha", "title": "Alpha", "views": {"read": 1, "quiz": 2}}))
    manifest = {"format": 1, "book": {"id": "alpha", "title": "Alpha",
                                      "summary": "s", "cover": None}}
    (folder / "data/manifest.enc").write_bytes(
        seal(json.dumps(manifest).encode()))
    (folder / "data/ch/c01.enc").write_bytes(seal(chapter))
    (folder / "media/pic.enc").write_bytes(seal(b"\x89PNG", False))
    bank = {"id": "alpha", "book": "Alpha",
            "questions": questions or [{"id": "q1", "unit": "u1"}]}
    (folder / "quiz/questions.enc").write_bytes(
        seal(json.dumps(bank).encode()))


@unittest.skipUnless(LIBRARY, "needs a checkout of eckko/library")
class PublishTests(unittest.TestCase):
    """Publishing, orphans, refusals and the stored state."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.built = Path(self.tmp.name) / "built"
        self.book = Path(self.tmp.name) / "book"
        self.book.mkdir()
        make_built(self.built)
        self.s3 = FakeS3()
        self.id = publish_r2.claim_id(self.s3, BUCKET, KEY, REPO)
        self.base = "p/%s/" % self.id

    def run_publish(self, **kwargs):
        """Publish with the fixture; returns the counts."""
        return publish_r2.publish(self.s3, BUCKET, self.built, self.book,
                                  KEY, self.id, **kwargs)

    def test_first_run_uploads_everything_card_last(self):
        self.s3.puts.clear()
        counts = self.run_publish(tags=["habit"])
        self.assertEqual(counts["uploaded"], counts["files"])
        self.assertEqual(self.s3.puts[-1], self.base + "card.enc")
        self.assertLess(self.s3.puts.index(self.base + "data/ch/c01.enc"),
                        self.s3.puts.index(self.base + "data/manifest.enc"))
        for key, (body, _) in self.s3.store.items():
            self.assertEqual(body[:4], b"RQE1", key)

    def test_pdf_chunks_are_uploaded_stored_as_they_are(self):
        (self.built / "pdf").mkdir()
        (self.built / "pdf/index.enc").write_bytes(seal(b'{"pages": 1}'))
        (self.built / "pdf/c000.enc").write_bytes(seal(b"%PDF-1.7 x", False))
        self.run_publish(tags=[])
        self.assertIn(self.base + "pdf/index.enc", self.s3.store)
        self.assertIn(self.base + "pdf/c000.enc", self.s3.store)
        for name in ("pdf/index.enc", "pdf/c000.enc"):
            self.assertEqual(self.s3.store[self.base + name][0][:4], b"RQE1")
        flags = self.s3.store[self.base + "pdf/c000.enc"][0][4]
        self.assertEqual(flags & 1, 0, "a PDF is not compressed again")
        self.assertEqual(opaque.unseal(
            KEY, self.s3.store[self.base + "pdf/c000.enc"][0]),
            b"%PDF-1.7 x")

    def test_notes_pdf_chunks_are_uploaded_too(self):
        (self.built / "notespdf").mkdir()
        (self.built / "notespdf/index.enc").write_bytes(seal(b'{"pages": 1}'))
        (self.built / "notespdf/c000.enc").write_bytes(
            seal(b"%PDF-1.7 n", False))
        self.run_publish(tags=[])
        for name in ("notespdf/index.enc", "notespdf/c000.enc"):
            self.assertIn(self.base + name, self.s3.store)
        self.assertEqual(self.s3.store[self.base + "notespdf/c000.enc"][0][4]
                         & 1, 0)

    def test_a_plain_pdf_chunk_is_refused(self):
        (self.built / "pdf").mkdir()
        (self.built / "pdf/c000.pdf").write_bytes(b"%PDF-1.7 x")
        with self.assertRaises(publish_r2.PublishError):
            self.run_publish(tags=[])

    def test_card_holds_counts_and_decrypts(self):
        self.run_publish(tags=["habit"], author="A. Writer")
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual((card["t"], card["a"], card["tags"]),
                         ("Alpha", "A. Writer", ["habit"]))
        self.assertEqual((card["ch"], card["q"]), (1, 1))
        self.assertEqual(card["views"], ["quiz", "read"])

    def test_card_counts_knowledge_chunks(self):
        self.run_publish(tags=[])
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual(card["kn"], 0)   # a book with no knowledge file
        doc = {"nodes": [], "chunks": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}
        (self.built / "data/knowledge.enc").write_bytes(
            seal(json.dumps(doc).encode()))
        self.run_publish(tags=[])
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual(card["kn"], 3)

    def test_card_names_the_repo_for_the_app(self):
        self.run_publish(tags=["habit"], repo="alpha-book")
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual(card["repo"], "alpha-book")

    def test_author_falls_back_to_questions_json(self):
        (self.book / "questions.json").write_text('{"author": "Q. Json"}')
        self.run_publish()
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual(card["a"], "Q. Json")

    def test_author_of_an_epub_only_book_comes_from_the_build(self):
        # no questions.json in the book repo; build_book.py wrote the author
        # it read from the EPUB into book.json
        (self.built / "book.json").write_text(json.dumps(
            {"id": "b", "title": "Bare", "author": "E. Pub",
             "views": {"read": "read"}}))
        self.run_publish()
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual((card["t"], card["a"], card["views"]),
                         ("Bare", "E. Pub", ["read"]))

    def test_author_given_to_publish_beats_the_epub(self):
        (self.built / "book.json").write_text(json.dumps(
            {"id": "b", "title": "Bare", "author": "E. Pub", "views": {}}))
        self.run_publish(author="Given")
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual(card["a"], "Given")

    def test_title_and_author_fall_back_to_book_json(self):
        (self.built / "book.json").write_text('{"id": "b", "title": "", "views": {}}')
        folder = self.book / "book-structure"
        folder.mkdir(exist_ok=True)
        (folder / "book.json").write_text(
            '{"title": "Real Title", "authors": ["A. One", "B. Two"]}')
        self.run_publish()
        card = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "card.enc"][0]))
        self.assertEqual((card["t"], card["a"]), ("Real Title", "A. One, B. Two"))

    def test_second_run_uploads_nothing(self):
        self.run_publish()
        self.s3.puts.clear()
        self.assertEqual(self.run_publish()["uploaded"], 0)
        self.assertEqual(self.s3.puts, [])

    def test_changed_chapter_uploads_chapter_and_card(self):
        self.run_publish()
        self.s3.puts.clear()
        (self.built / "data/ch/c01.enc").write_bytes(seal(b'{"nodes":[1]}'))
        self.run_publish()
        self.assertEqual(sorted(self.s3.puts), sorted(
            [self.base + "data/ch/c01.enc", self.base + "card.enc"]))

    def test_added_time_is_kept(self):
        self.run_publish()
        first = opaque.unseal(KEY, self.s3.store[self.base + "card.enc"][0])
        self.run_publish()
        again = opaque.unseal(KEY, self.s3.store[self.base + "card.enc"][0])
        self.assertEqual(json.loads(first)["added"],
                         json.loads(again)["added"])

    def test_orphan_is_removed_and_other_books_kept(self):
        self.run_publish()
        self.s3.store[self.base + "data/ch/old.enc"] = (b"x", {})
        other = "p/%s/card.enc" % ("cd" * 16)
        self.s3.store[other] = (b"x", {})
        counts = self.run_publish()
        self.assertEqual(counts["deleted"], 1)
        self.assertNotIn(self.base + "data/ch/old.enc", self.s3.store)
        self.assertIn(other, self.s3.store)

    def test_dry_run_writes_nothing(self):
        before = dict(self.s3.store)
        counts = self.run_publish(dry_run=True)
        self.assertGreater(counts["uploaded"], 0)
        self.assertEqual(self.s3.store, before)

    def test_plain_or_unreadable_file_is_refused(self):
        (self.built / "data/ch/plain.txt").write_text("hello")
        with self.assertRaises(publish_r2.PublishError):
            self.run_publish()
        (self.built / "data/ch/plain.txt").unlink()
        (self.built / "data/ch/c01.enc").write_bytes(b"NOPE" + b"0" * 60)
        with self.assertRaises(publish_r2.PublishError):
            self.run_publish()
        self.assertFalse([k for k in self.s3.store if k.startswith("p/")])

    def test_big_bank_is_split_and_listed(self):
        bank = [{"id": "q%d" % i, "unit": "u%d" % (i % 2)}
                for i in range(6)]
        make_built(self.built, questions=bank)
        self.run_publish()
        parts = json.loads(opaque.unseal(
            KEY, self.s3.store[self.base + "quiz/parts.enc"][0]))
        self.assertEqual(parts, ["quiz/q/u0.enc", "quiz/q/u1.enc"])
        self.assertNotIn(self.base + "quiz/questions.enc", self.s3.store)

    def test_keys_name_nothing(self):
        self.run_publish(tags=["habit"])
        for key in self.s3.store:
            self.assertRegex(key, r"^p/[0-9a-f]{32}/(card|cover)\.enc$|"
                             r"^p/[0-9a-f]{32}/(data|media|quiz)/|"
                             r"^state/[0-9a-f]{32}\.enc$")
            self.assertNotIn(REPO, key)


@unittest.skipUnless(LIBRARY, "needs a checkout of eckko/library")
class StateTests(unittest.TestCase):
    """The book id and the skip check."""

    def setUp(self):
        self.s3 = FakeS3()

    def test_id_is_made_once_and_kept(self):
        first = publish_r2.claim_id(self.s3, BUCKET, KEY, REPO)
        self.assertRegex(first, r"^[0-9a-f]{32}$")
        self.assertEqual(publish_r2.claim_id(self.s3, BUCKET, KEY, REPO),
                         first)
        other = publish_r2.claim_id(self.s3, BUCKET, KEY, "beta-repo")
        self.assertNotEqual(first, other)

    def test_lost_race_uses_the_stored_id(self):
        book_id = publish_r2.claim_id(self.s3, BUCKET, KEY, REPO)
        self.assertFalse(publish_r2.write_state(
            self.s3, BUCKET, KEY, REPO, {"id": "f" * 32}, create_only=True))
        self.assertEqual(publish_r2.read_state(
            self.s3, BUCKET, KEY, REPO)["id"], book_id)

    def test_state_is_sealed_and_names_nothing(self):
        publish_r2.claim_id(self.s3, BUCKET, KEY, REPO)
        (key, (body, _)), = self.s3.store.items()
        self.assertNotIn(REPO, key)
        self.assertEqual(body[:4], b"RQE1")
        self.assertNotIn(REPO.encode(), body)

    def test_skip_needs_same_commit_and_tag(self):
        book_id = publish_r2.claim_id(self.s3, BUCKET, KEY, REPO)
        check = lambda **kw: publish_r2.should_skip(
            self.s3, BUCKET, KEY, REPO, kw.get("c", "abc"),
            kw.get("t", "1.0.4"), kw.get("force", False))
        self.assertFalse(check())      # never published
        publish_r2.write_state(self.s3, BUCKET, KEY, REPO, {
            "id": book_id, "commit": "abc", "tool_tag": "1.0.4"})
        self.assertTrue(check())
        self.assertFalse(check(c="def"))
        self.assertFalse(check(t="1.0.5"))
        self.assertFalse(check(force=True))

    def test_main_check_and_publish(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp)
        built, book = tmp / "built", tmp / "book"
        book.mkdir()
        make_built(built)
        os.environ.update(LIBRARY_KEY=KEY.hex(), R2_BUCKET=BUCKET)
        os.environ.pop("WORKER_URL", None)
        common = ["--library", str(LIBRARY), "--repo", REPO,
                  "--commit", "c1", "--tool-tag", "1.0.4"]
        run = lambda *a: publish_r2.main(list(a) + common, self.s3)
        self.assertEqual(run("check"), 0)
        self.assertEqual(run("publish", "--built", str(built),
                             "--book", str(book), "--subject-tag", "habit"), 0)
        self.assertTrue(publish_r2.should_skip(
            self.s3, BUCKET, KEY, REPO, "c1", "1.0.4"))
        self.assertEqual(run("publish", "--built", str(built),
                             "--book", str(book), "--dry-run"), 0)



def png(color, size=(40, 60)):
    """PNG bytes of a plain picture."""
    import io
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def webp_color(data):
    import io
    from PIL import Image
    return Image.open(io.BytesIO(data)).convert("RGB").getpixel((1, 1))


class CoverChoice(unittest.TestCase):
    """images/cover.* in the book repo wins; the book's own cover is the fallback."""

    def setUp(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.book = Path(self.tmp.name)
        (self.book / "images").mkdir()
        manifest = json.dumps({"book": {"cover": "b/front/cover"}}).encode()
        self.files = {publish_r2.MANIFEST_PATH: (manifest, True),
                      "media/b_front_cover.enc": (png((255, 0, 0)), False)}

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_book_own_cover_is_used_without_an_images_file(self):
        out = publish_r2.make_cover(self.files, str(self.book))
        r, g, b = webp_color(out)
        self.assertGreater(r, 200)
        self.assertLess(g, 60)

    def test_uppercase_extension_is_found(self):
        (self.book / "images/cover.png").unlink(missing_ok=True)
        (self.book / "images/cover.JPG").write_bytes(b"x")
        self.assertTrue(publish_r2.find_cover_file(str(self.book)).endswith("cover.JPG"))

    def test_images_cover_wins(self):
        (self.book / "images/cover.png").write_bytes(png((0, 0, 255)))
        r, g, b = webp_color(publish_r2.make_cover(self.files, str(self.book)))
        self.assertGreater(b, 200)
        self.assertLess(r, 60)

    def test_other_extensions_and_order(self):
        (self.book / "images/cover.jpg").write_bytes(png((0, 255, 0)))
        r, g, b = webp_color(publish_r2.make_cover(self.files, str(self.book)))
        self.assertGreater(g, 200)
        (self.book / "images/cover.png").write_bytes(png((0, 0, 255)))
        r, g, b = webp_color(publish_r2.make_cover(self.files, str(self.book)))
        self.assertGreater(b, 200)  # cover.png comes before cover.jpg

    def test_images_cover_alone_is_enough_for_a_book_with_no_cover(self):
        (self.book / "images/cover.png").write_bytes(png((0, 0, 255)))
        files = {publish_r2.MANIFEST_PATH:
                 (json.dumps({"book": {"cover": None}}).encode(), True)}
        self.assertIsNotNone(publish_r2.make_cover(files, str(self.book)))
        self.assertIsNone(publish_r2.make_cover(files, None))

    def test_unreadable_images_cover_falls_back(self):
        (self.book / "images/cover.png").write_bytes(b"not a picture")
        r, g, b = webp_color(publish_r2.make_cover(self.files, str(self.book)))
        self.assertGreater(r, 200)

    def test_favicon_is_never_the_cover(self):
        (self.book / "images/favicon.png").write_bytes(png((0, 0, 255)))
        r, g, b = webp_color(publish_r2.make_cover(self.files, str(self.book)))
        self.assertGreater(r, 200)

    def test_size_is_a_thumbnail(self):
        import io
        from PIL import Image
        (self.book / "images/cover.png").write_bytes(png((1, 2, 3), (800, 1200)))
        out = publish_r2.make_cover(self.files, str(self.book))
        self.assertLessEqual(Image.open(io.BytesIO(out)).size, (200, 300))


if __name__ == "__main__":
    unittest.main()
