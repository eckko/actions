# Actions

The pipeline for the book repos. **Keep this repo private**: its secrets can
write to every book repo.

| Workflow | What it does |
|---|---|
| `create-book.yml` | Makes a new private, empty book repo that already meets the Update book standard: one first commit on `main` (`release.yml`, `ReadMe.md`, `book-structure/book.json` with the display title, the empty `user-verified-*.md` files (structure, notes, questions, book, shorts), and `images/cover.jpg` when a cover was sent), topics (`book` plus the tags you type), the same merge, release and Actions settings as Update book, read back; no secrets or variables, no template. The repo name is made from the title (`tools/book_slug.py`: lower case, accents dropped, spaces and underscores to hyphens, other characters removed). Run from the library app (More > My shelf > Create book): the app commits the cover to `covers/<request_id>.jpg` in the private repo `eckko/working-desk` (this repo is public, so covers are never committed here), then dispatches the workflow; the workflow fetches the cover from there into the new repo, deletes the staged file on success (a failed run keeps it; `BOOK_PIPELINE_TOKEN` needs Contents read and write on `working-desk`) and starts Refresh library for the book. A book with only a title and cover is listed in the app with Read, Notes and Test off. Ends with the checklist (a new repo has no book file yet; that never fails the run) |
| `update-book.yml` | Brings one book repo to the standard in `claude-memory` `book-repo-properties.md`: data only (whitelisted paths), merge/branch settings, the topic `book` required (other topics only listed), empty description, release immutability, no Actions secrets or variables, private, works on the default branch (extra branches only warn), branch protection on the default branch, the `release` workflow only, `references/` named `book.*` and `notes.*`, `book-structure/user-reports/` sign-off files, a rebuilt `ReadMe.md`, a `references/notes.pdf` left by the large-print trial (fonts x2.5) replaced by the plain PDF of `notes.docx`, same layout as the DOCX (any other `notes.pdf` is left alone), a required `images/cover.*` (checked, not made), and a checklist of every point. Files go in by pull request, which the run merges itself after applying the settings (not in a dry run; a merge GitHub refuses fails the run and leaves the pull request open); checks are in `tools/book_repo.py`, `tools/book_settings.py` and `tools/notes_pdf.py` |
| `sweep-books.yml` | Runs Update book, Refresh library or Book status for every book with a topic or topics (repos with topic `book` and any of the topics), dry run by default. Type `all` as the topic for every book except those with the topic `sanskrit`. Update book: one run per book, a few at a time, one pull request each (merged by the run). Refresh library: one run for all the books, `force` to rebuild unchanged ones. Book status: one run for all the books. The summary lists each book with its result (and pull request) |
| `refresh-library.yml` | The pull model for the one-ui library. Give it book repo names, `changed` or `all`: for each book it builds the encrypted files (the build tools in `eckko/library`, `tools/`), uploads the changed ones to the private R2 bucket behind the Worker, and pings it. Book repos stay data only. Finds everything by convention (see below); keeps each book's id and last-refresh state in the bucket. When the books are done it starts Book status for the same books (not on a dry run), so a book new to the library has its status straight away |
| `book-status.yml` | Manual run, a Sweep books step, or started by Refresh library for the books it looked at: works out each book repo's artifact table (cover, book files, verified TOC, notes, questions, shorts, latest tag and commit) and uploads it to the library bucket for the MCP tool `book_status` (see "The artifact table"); each book's card also has its name, authors, GitHub url and topics, and the commit that was checked |

Repos it works with: the book repos (topic `book`) and `eckko/library` (the
build tools and the app).

## Refresh library (one-ui)

Run **Refresh library** whenever you publish or change a book. Tools:
`tools/publish_r2.py` (check, then upload) and `tools/refresh_job.py` (which
files, which tags). Tests: `python3 tests/test_publish_r2.py` (needs a
checkout of `eckko/library`: set `LIBRARY_DIR` or keep it next to this repo)
and `python3 tests/test_refresh_job.py`.

**Cover:** the home page card uses `images/cover.png` (or `.jpg`, `.jpeg`, `.webp`) from the book repo when it exists, otherwise the cover image inside the book's EPUB. It is resized to a small WebP (needs Pillow) and encrypted as `cover.enc`. `images/favicon.png` is only the tab icon and is never used. With neither, the home page shows a generated cover.

- **Finds by convention, no per-book settings:** the book EPUB and the notes
  EPUB in `references/` (the notes one has "notes" in its name), the tags from
  the repo's topics (all but `book`), the author from `questions.json`, else
  from `book-structure/book.json`, else from the EPUB. A book with no EPUB is
  built as quiz-only when `questions.json` has questions.
- **The PDF view is a build flag:** when `references/` holds `book.pdf` (any
  letter case) the workflow passes `--pdf` to the build, the book gets the
  app's "Open the PDF" button, and the PDF is published as encrypted page
  chunks (`pdf/`). `references/notes.pdf` (any letter case) is picked the same way as `--notes-pdf`: Notes becomes a split button and the notes PDF is published as `notespdf/`. No other PDF is ever picked. Needs
  the build tools of `eckko/library` with `--pdf` and `--notes-pdf` (its PDF view change must be
  merged first, or a book with a `book.pdf` fails to build). A PDF alone does
  not make a book buildable: it needs the EPUB or `questions.json` for its title.
- **A title is enough:** a repo whose only content is `book-structure/book.json`
  with a `title` (what Create book writes) is built as a listing: the card has
  the title, the tags and the cover (`images/cover.*`), and Read, Notes and
  Test are off. Needs the build tools of `eckko/library` with that behaviour
  (merge its "Create book" pull request first).
- **An EPUB is enough:** a book repo with nothing but `references/<book>.epub`
  builds and publishes. Title and author come from the EPUB, the chapters from
  its navigation (a `book-structure/` chapter map, when there is one, wins).
  What the book lacks is switched off in the app: no notes EPUB, no Notes
  button or tab; no `questions.json` (or no questions), no Test button, Quiz
  tab or quiz. The card's `views` lists what the book has (`read`, `notes`,
  `quiz`). Needs the build tools of `eckko/library` with this behaviour.
- **Skips unchanged books:** the bucket holds a sealed `state/<hash>.enc` per
  book with its id, last commit and tool tag. The same commit and tag skip
  the build; `force` or `all` override. A file whose content did not change is
  not uploaded again either.
- **Layout and Worker paths:** `p/<book id>/...`, see `tools/publish_r2.py` (the build
  itself lives in `eckko/library`, `tools/`). A new kind of file needs the Worker's
  allow-list widened first.
- **Renaming a book repo** changes its state key: the next refresh would
  publish it as a new book. Rename the repo, then move the id by hand (ask
  before doing it).

Needs on this repo: optional variable `LIBRARY_REF` (the `eckko/library`
branch, tag or commit to build with, default `main`; a book is rebuilt when
the `tools/` tree of that ref changes), secrets
`LIBRARY_KEY`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`,
`R2_BUCKET`, `WORKER_URL`, and the existing `BOOK_PIPELINE_TOKEN` (read
access is enough for this workflow; `eckko/library` is private, so that token
must be able to read it too, or set `LIBRARY_REPO_TOKEN` for the library
checkout alone). `LIBRARY_KEY` is the key the reader keeps
in Firestore at `users/<uid>/groups/library`.

## Sweep books

Takes one input, **`topics`**: one or more GitHub topics, space or comma
separated (for example `social`, or `habit writing`). The books are the repos of
the owner with the topic `book` and any of the topics (the same as the GitHub
search `user:<owner> topic:<topic>`). There are no subject sites to keep in sync
and no list to go stale: any topic works. Logic and tests: `tools/topic_input.py`,
`tests/test_topic_input.py`, `tools/sweep.sh`, `tests/test_sweep.py`.

Then pick the `step`:

- **update-book**: runs Update book for each book with the topics, a few at a time.
  Each book that needs a change gets a pull request, which Update book merges. Update book
  deletes a book's secrets and variables and requires the topic `book`.
- **refresh-library**: runs Refresh library once with every book with the topics
  (it builds up to three at a time itself). Needs the secrets in the Refresh
  library section. `force` rebuilds books that have not changed. No pull requests.
- **book-status**: runs Book status once with every book with the topics. Works
  out each book's artifact table and uploads it to the library bucket (needs the
  `R2_*` secrets). Dry run works it out and shows each book's counts in the Book
  status run summary, but uploads nothing. No pull requests.

Start with dry run on (the default) and "Only these books" set to one repo, read
the run, then run it for real, then do all the books. Books with none of the
topics are not found by the sweep; run the workflows for them one at a time.

## Secrets to keep

On this repo:

| Secret | Used for |
| --- | --- |
| `BOOK_PIPELINE_TOKEN` | creates repos, sets topics and settings, reads the book repos and `eckko/library`, starts workflows |
| `LIBRARY_KEY`, `R2_*`, `WORKER_URL` | Refresh library (see above); `R2_*` also Book status (artifact table) |

## Book status checks

The **Book status** workflow (`.github/workflows/book-status.yml`) runs when you
press "Run workflow", from Sweep books (step `book-status`, one run for all the
books of the topics you give) and after every Refresh library run that is not a
dry run (for the books that run looked at, so no book in the library is left
without a status). Give one or several repo names (space or comma
separated) or leave it blank for every book repo. Tick dry run to work out the
table and see each book's counts in the run summary without uploading it. It lists the book
repos (not archived, topic `book`, or the one you name) with their GitHub
default branch, visibility and topics, reads each one's git history and the few files the table needs, and
uploads the result to the library bucket. Nothing is changed in any book repo.

Secret on this repo: `BOOK_PIPELINE_TOKEN` (read access to the book repos, the
one Update book uses), plus the `R2_*` secrets of Refresh library for the
upload.

### The artifact table (library MCP `book_status`)

The same workflow also works out, per book, the table the library's MCP tool
`book_status` shows (`tools/book_artifacts.py`, tests
`python3 tests/test_book_artifacts.py`) and uploads it to the library's R2 bucket as
`admin/artifacts.json` (it keeps the books a run did not check). It needs the
same `R2_*` secrets as Refresh library. No book text is in it: statuses,
dates, counts, file names and chapter numbers.

Each book is stored as `{repo, name, url, branch, private, authors, topics, sha, checked, rows}`:

| Field | Where it comes from |
|---|---|
| `repo` | the repo name |
| `name` | the `title` of `book-structure/book.json`, else `metadata.title` of `structure.json`, else the repo name |
| `url` | `https://github.com/OWNER/REPO` |
| `branch` | the repo's default branch |
| `private` | `true` or `false` (null when not known) |
| `authors` | the `authors` list of `book-structure/book.json` (empty when there is none) |
| `topics` | the repo's GitHub topics |
| `sha` | the commit that was checked (the full id of HEAD) |
| `checked` | when it was checked (UTC, `YYYY-MM-DDTHH:MM:SSZ`) |
| `prev`, `prevAt` | each artifact's status (`ok` / `bad` / `na`) before the latest run that changed anything, and when that was checked; a run that changes nothing keeps them. The library's MCP tool `status_diff` reads them |
| `rows` | the rows below |

The Worker reads only `rows`. An older `admin/artifacts.json` whose books hold
only `rows` still merges and uploads; those books get the other fields the next
time they are checked.

Each row is green (`ok`), red (`bad`) or grey (`na`, cannot be checked yet),
with the date of the last commit touching the file and a comment:

| Row | Rule |
|---|---|
| cover | any `images/cover.*` (png, jpg, jpeg, webp, any letter case) is ok, else red |
| book.epub, book.pdf | `references/book.epub` / `book.pdf` exist, else red |
| user-verified-structure.md | `book-structure/user-reports/user-verified-structure.md`: a first line of `verified: true` is ok (green tick), whatever else the file holds. Without it, the file is grey (pending review) when it holds at least one numbered TOC line, and red when it is missing or holds no TOC line (a TOC still has to be uploaded) |
| TOC | `structure.json` nodes and the verified TOC have the same numbers and titles (both ways); grey until the verified TOC is ok |
| notes.pdf, notes.epub, notes.docx | the file exists (else red) and every part, chapter and appendix title of the verified TOC is in it (PDF: bookmarks, then page text); grey until the verified TOC is ok |
| questions | `questions.json` exists with questions (else red) and every chapter of the verified TOC (more than 300 words, not under `excludedNodes`) has a question, by `node` or by unit title; grey until the verified TOC is ok |
| shorts.json | `shorts.json` (the Shorts tab) keeps the shorts contract: 1 to 30 groups of 2 to 5 cards, known card types, an answer on every recall card, and, when the structure can be read, its `structure.sha256` matches. Version 1 puts a `node` on every group and card; version 2 has none, and `book-structure/links/shorts.json` must list every group and card under a node of the TOC (`structure.json`) and match both files' sha256 (questions.json 2.x.x is checked the same way against `links/quiz.json`); grey when the file is not written yet, red when it breaks the contract |
| latest tag | the newest tag (shown as the status in the all-books table), else grey |
| latest commit | the newest commit of the repo (short id shown as the status in the all-books table; the date and subject line in the comment) |

The `verified: true` first line marks a structure you have checked: a file without it is not counted. The numbers are the
`structure.json` node numbers (`7.1`), not the book's own chapter numbers.
