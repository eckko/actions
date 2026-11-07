# Actions

The pipeline for the book and subject repos. **Keep this repo private**: its
secrets can write to every book and subject repo. The hub's admin tools (Add a
book, Update a book in `eckko/group-ui`) start these workflows through the
GitHub API; set `admin.pipeline` in a subject's settings if the repo is not
`<owner>/actions`.

| Workflow | What it does |
|---|---|
| `create-book.yml` | Makes a private book repo from `eckko/item-template`, sets its description, topics (`book`, the subject), secrets, variable and pull request settings |
| `update-book.yml` | Brings a book repo in line with `item-template` (non-data files, by pull request) and resets topics, secrets, variables and settings. Never touches `questions.json`, `references/`, `media/`, `images/`, `book-structure/`, `docs/`, `CLAUDE.md` or `.itemrc` |
| `add-subject.yml` | Makes a new public subject repo from `eckko/group-template`: topic `subject`, Pages from `main`, `SUBJECT_KEY` (from `SUBJECT_SECRET_<SUBJECT>`); says whether `REPO_SECRET_<SUBJECT>` still has to be added |
| `sweep-books.yml` | Runs Update book, or Plain media, for every book of a subject, a few at a time, dry run by default; the summary lists each book with its result and pull request |
| `add-structure.yml` | The no-LLM half of the add-structure skill, for one book repo: takes the EPUB from `references/` (fails when there is none or more than one), extracts the numbered heading structure, runs the internal checks, and pushes `book-structure/`, a README structure tree and (if missing) an empty `questions.json` to a new branch `feat/<date>/add-structure/v<n>` of the book. Never touches the default branch; Auto PR opens the pull request. No online verification (needs the skill). Tools come from `eckko/claude-memory` (`skill_ref`); `BOOK_PIPELINE_TOKEN` must be able to read it |
| `plain-media.yml` | Converts one old book's `media/*.enc` to plain `media/<id>.<ext>` (item-ui's `tools/plain_media.py`), via a pull request |
| `update-subject.yml` | Writes a subject's `.itemrc` and `.grouprc` and starts the publish workflow of every book of that subject (found by topic) |
| `check-books.yml` | Nightly: reads each book repo's git metadata and writes the admin status to Firestore |
| `auto-pr.yml` | Opens a pull request when a branch is first pushed |

Repos it works with: `eckko/item-template` (book shell), `eckko/group-template`
(subject site shell), `eckko/item-ui` and `eckko/group-ui` (the code, by tag).

## Choosing a subject

Create book, Update book and Update subject take the subject two ways:

- **`subject`** (text): type the name of any subject site. It wins when filled in.
  The hub sends its subject here.
- **`subject_list`** (dropdown): a shortcut for the usual subjects, used only when
  the text field is blank. It starts at `choose`, which is rejected.

Either way the name must be a repo of the owner with the topic `subject` (the
same topic the hub searches), or the run fails and lists the valid names. So a
new subject needs no edit here: give its repo the topic `subject` and add its
`REPO_SECRET_<SUBJECT>` secret (capitals, hyphens as underscores). The dropdown
options are only a convenience and may go stale. Update book also accepts
`no change` to keep the book's subject. Logic and tests: `tools/subject_input.py`,
`tests/test_subject_input.py`.

## Secrets to keep

On this repo (names in capitals, hyphens as underscores):

| Secret | How many | Used for |
| --- | --- | --- |
| `BOOK_PIPELINE_TOKEN` | one | creates repos, sets topics/Pages/secrets, runs workflows |
| `FIREBASE_SERVICE_ACCOUNT` | one | status checks |
| `REPO_SECRET_<SUBJECT>` | one per subject | token for that subject's repo; copied into book repos as `SUBJECT_REPO_TOKEN` |
| `SUBJECT_SECRET_<SUBJECT>` | one per subject | the subject's encryption key (64 hex or 32-byte base64); copied into the subject repo and its book repos as `SUBJECT_KEY` |

The same key is what a reader keeps in Firestore at `users/<uid>/groups/<subject>`
(field `key`; the document id is the repo name). Create, Update book and Add
subject fail early when the subject's `SUBJECT_SECRET_<SUBJECT>` is missing.

**Changing a subject's key**: save the new value as `SUBJECT_SECRET_<SUBJECT>`;
run Update book for every book of the subject (or the sweep); run Update subject
with **reset** ticked (it clears `index.enc` and the pool, which the new key
cannot read, and publishes every book again; book ids and reader progress start
over); replace the readers' Firestore documents.

## Moving existing books to the new template

For each old book, in this order (the sweep can do each step for a whole subject):

1. **Update book**: the new template files, secrets, topics, settings. It also creates `.itemrc` from the old `book.json` `templateVersion` (a book with no usable pin gets the template's). Merge its pull request.
2. **Plain media**: converts `media/*.enc` (hidden with the public stand-in key) to plain `media/<id>.<ext>`, and raises `.itemrc` to the item-ui tag used if it is older. Merge its pull request. A book whose media used another key stops with a message.
3. Run the book's publish workflow.

Start with **Sweep books**, `step` update-book, dry run on, "Only these books" set to one repo. Read its run, run it for real, check the pull request, then do the whole subject, then repeat with `step` plain-media. Update book clears a book's secrets and sets the two it needs again. Books with no subject topic are not found by the sweep; run the workflows for them one at a time.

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
