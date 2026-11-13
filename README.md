# Actions

The pipeline for the book and subject repos. **Keep this repo private**: its
secrets can write to every book and subject repo. The hub's admin tools (Add a
book, Update a book in `eckko/group-ui`) start these workflows through the
GitHub API; set `admin.pipeline` in a subject's settings if the repo is not
`<owner>/actions`.

| Workflow | What it does |
|---|---|
| `create-book.yml` | Makes a new private, empty book repo that already meets the Update book standard: one first commit on `main` (`release.yml`, `ReadMe.md`, the empty `user-verified-*.md` files), topics (`book` plus the ones you type), the same merge, release and Actions settings as Update book, read back; no secrets or variables, no template. Ends with the checklist (a new repo has no book file or cover yet; that never fails the run) |
| `update-book.yml` | Brings one book repo to the standard in `claude-memory` `book-repo-properties.md`: data only (whitelisted paths), merge/branch settings, the topic `book` required (other topics only listed), empty description, release immutability, no Actions secrets or variables, private and one branch (fails otherwise), branch protection on main, the `release` workflow only, `references/` named `book.*` and `notes.*`, `book-structure/user-reports/` sign-off files, a rebuilt `ReadMe.md`, a required `images/cover.*` (checked, not made), and a checklist of every point. Files go in by pull request; checks are in `tools/book_repo.py` and `tools/book_settings.py` |
| `add-subject.yml` | Makes a new public subject repo from `eckko/group-template`: topic `subject`, Pages from `main`, `SUBJECT_KEY` (from `SUBJECT_SECRET_<SUBJECT>`); says whether `REPO_SECRET_<SUBJECT>` still has to be added |
| `sweep-books.yml` | Runs Update book, or Plain media, for every book of a subject, a few at a time, dry run by default; the summary lists each book with its result and pull request |
| `add-structure.yml` | The no-LLM half of the add-structure skill, for one book repo: takes the EPUB from `references/` (fails when there is none or more than one), extracts the numbered heading structure, runs the internal checks, and pushes `book-structure/`, a README structure tree and (if missing) an empty `questions.json` to a new branch `feat/<date>/add-structure/v<n>` of the book. Never touches the default branch; opens and assigns the pull request itself. No online verification (needs the skill). Tools come from `eckko/claude-memory` (`skill_ref`); `BOOK_PIPELINE_TOKEN` must be able to read it |
| `plain-media.yml` | Converts old books' `media/*.enc` to plain `media/<id>.<ext>` (item-ui's `tools/plain_media.py` at `ITEM_UI_TAG`), one pull request per book. Input: repo names or `all`, plus dry run. No subject, no `.itemrc` |
| `refresh-library.yml` | The pull model for the one-ui library. Give it book repo names, `changed` or `all`: for each book it builds the encrypted files (the build tools in `eckko/library`, `tools/`), uploads the changed ones to the private R2 bucket behind the Worker, and pings it. Book repos stay data only. Finds everything by convention (see below); keeps each book's id and last-refresh state in the bucket |
| `update-subject.yml` | Writes a subject's `.itemrc` and `.grouprc` and starts the publish workflow of every book of that subject (found by topic) |
| `check-books.yml` | Nightly: reads each book repo's git metadata and writes the admin status to Firestore |
| `release-books.yml` | Creates a tag and GitHub release (default `1.0.0`) on `main` of every book repo (topic `book`). Skips repos with topic `sanskrit`, a skip list (default: `head-first-design-patterns`, `working-effectively-with-legacy-code`), repos whose default branch is not `main`, and repos that already have the tag. Dry run by default; the summary lists every repo. `BOOK_PIPELINE_TOKEN` needs write access to Contents |

Repos it works with: `eckko/item-template` (book shell), `eckko/group-template`
(subject site shell), `eckko/item-ui` and `eckko/group-ui` (the code, by tag).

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
- **Layout and Worker paths:** `p/<book id>/...`, see item-ui's
  `ai-context/r2-publish.md` (the build itself now lives in `eckko/library`, `tools/`). A new kind of file needs the Worker's allow-list
  widened first.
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

## Choosing a subject

Update subject takes the subject two ways (Create book and Update book have no subject input:
Update book only requires the topic `book` and lists the other topics; Create book takes
optional extra topics, e.g. the subject, in its `topics` field):

- **`subject`** (text): type the name of any subject site. It wins when filled in.
  The hub sends its subject here.
- **`subject_list`** (dropdown): a shortcut for the usual subjects, used only when
  the text field is blank. It starts at `choose`, which is rejected.

Either way the name must be a repo of the owner with the topic `subject` (the
same topic the hub searches), or the run fails and lists the valid names. So a
new subject needs no edit here: give its repo the topic `subject` and add its
`REPO_SECRET_<SUBJECT>` secret (capitals, hyphens as underscores). The dropdown
options are only a convenience and may go stale. Logic and tests: `tools/subject_input.py`,
`tests/test_subject_input.py`.

## Secrets to keep

On this repo (names in capitals, hyphens as underscores):

| Secret | How many | Used for |
| --- | --- | --- |
| `BOOK_PIPELINE_TOKEN` | one | creates repos, sets topics/Pages/secrets, runs workflows |
| `FIREBASE_SERVICE_ACCOUNT` | one | status checks |
| `REPO_SECRET_<SUBJECT>` | one per subject | token for that subject's repo (used by the subject workflows; book repos get no secrets) |
| `SUBJECT_SECRET_<SUBJECT>` | one per subject | the subject's encryption key (64 hex or 32-byte base64); copied into the subject repo as `SUBJECT_KEY` |

The same key is what a reader keeps in Firestore at `users/<uid>/groups/<subject>`
(field `key`; the document id is the repo name). Add subject fails early when the
subject's `SUBJECT_SECRET_<SUBJECT>` is missing. Create book and Update book need
neither secret.

**Changing a subject's key**: save the new value as `SUBJECT_SECRET_<SUBJECT>`;
run Update book for every book of the subject (or the sweep); run Update subject
with **reset** ticked (it clears `index.enc` and the pool, which the new key
cannot read, and publishes every book again; book ids and reader progress start
over); replace the readers' Firestore documents.

## Moving existing books to the new template

For each old book, in this order (the sweep can do each step for a whole subject):

1. **Update book**: cleans the repo to data only, requires the topic `book` (other topics untouched), sets settings, deletes secrets and variables, adds branch protection and the two workflows. Merge its pull request, then run it again to see the checklist (a second run stops while the first run's branch still exists). It no longer copies the template's code or `.itemrc`, so a book it has run on is not published from its own repo until the central publish exists.
2. **Plain media**: converts `media/*.enc` (hidden with the public stand-in key) to plain `media/<id>.<ext>` for the books you list. Merge its pull requests. A book whose media used another key stops with a message.
3. Run the book's publish workflow.

Start with **Sweep books**, `step` update-book, dry run on, "Only these books" set to one repo. Read its run, run it for real, check the pull request, then do the whole subject, then repeat with `step` plain-media. Update book deletes a book's secrets and variables and sets the subject as the book's topic. Books with no subject topic are not found by the sweep; run the workflows for them one at a time.

## Book status checks

The **Check books** workflow (`.github/workflows/check-books.yml`) feeds the
admin "Status" page of the subject sites. Every night, and whenever you press
"Run workflow", it reads each book repo's git metadata (no book file is
downloaded) and writes the automatic facts to Firestore, `bookStatus/<repo>`.
Your own sign-offs in the page are stored in the same document and are never
overwritten.

Secrets on this repo: `BOOK_PIPELINE_TOKEN` (read access to the book repos,
the one Update book uses) and `FIREBASE_SERVICE_ACCOUNT` (the JSON key of a
Firebase service account, as text).

File conventions the checks rely on, per book repo:

| stage | what is looked for |
|---|---|
| Files | `references/` `.epub`, `.pdf`, `.docx` whose name does **not** contain "notes" (EPUB and PDF required, DOCX optional) |
| Structure | anything in `book-structure/` (the folder is hashed) |
| Notes | `references/` `.epub`, `.pdf`, `.docx` whose name contains "notes" (all three required) |
| Quiz | `questions.json` that is not the template's sample and has at least one unit |

A hash is git's own blob id, so it changes exactly when a file's content does.
Run the tests with `python3 tests/test_book_status.py`.
