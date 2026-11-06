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
| `add-subject.yml` | Makes a new public subject repo from `eckko/group-template`: topic `subject`, Pages from `main`, `SUBJECT_KEY`; says whether `REPO_SECRET_<SUBJECT>` still has to be added |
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
