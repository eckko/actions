#!/usr/bin/env bash
# Runs one step for every book repo with a topic (or any of several topics)
# and writes a summary.
# Used by .github/workflows/sweep-books.yml.
#   update-book       one Update book run per book, a few at a time
#   refresh-library   ONE Refresh library run for all the books (it builds them
#                     in parallel itself, and its concurrency group would drop
#                     queued runs if each book were started separately)
#   book-status       ONE Book status run for all the books (works out their
#                     artifact table and uploads it; dry run uploads nothing)
#
# Env:
#   OWNER, TOPICS         the account and the topics, space separated (already
#                         cleaned). Books: topic "book" and any of the topics.
#                         TOPICS="all": every book (topic "book") except those
#                         with the topic "sanskrit".
#   PIPELINE_REPO         owner/name of the repo that holds the workflows
#   STEP                  "update-book" (default), "refresh-library" or
#                         "book-status"
#   DRY_RUN               "true" (default) or "false"
#   FORCE                 "true" or "false" (default): refresh-library only,
#                         rebuild even when nothing changed
#   BATCH                 update-book: books run at the same time (default 5)
#   ONLY                  optional, comma separated book repo names to run
#   GH_TOKEN              pipeline token: reads the book repos
#   RUN_TOKEN             token that may start and read workflow runs here
#   POLL_SECONDS          wait between checks (default 20)
#   WAIT_MAX_SECONDS      longest wait for one batch or run (default 2700 for
#                         update-book, 20000 for refresh-library)
#   OUT                   folder for results.tsv and summary.md (default .)
# A result line: repo <TAB> state <TAB> run url <TAB> pull request url
# (refresh-library and book-status: every book shares the one run, and has no
# pull request)
# Exit 1 when any book failed or never started.
set -uo pipefail

: "${OWNER:?}" "${TOPICS:?}" "${PIPELINE_REPO:?}"
DRY_RUN="${DRY_RUN:-true}"
BATCH="${BATCH:-5}"
POLL="${POLL_SECONDS:-20}"
FORCE="${FORCE:-false}"
OUT="${OUT:-.}"
RUN_TOKEN="${RUN_TOKEN:-$GH_TOKEN}"
STEP="${STEP:-update-book}"
case "$STEP" in
  update-book) WORKFLOW="update-book.yml"; PR_PREFIX="chore/update-book/"; WAIT_MAX="${WAIT_MAX_SECONDS:-2700}" ;;
  refresh-library) WORKFLOW="refresh-library.yml"; PR_PREFIX=""; WAIT_MAX="${WAIT_MAX_SECONDS:-20000}" ;;
  book-status) WORKFLOW="book-status.yml"; PR_PREFIX=""; WAIT_MAX="${WAIT_MAX_SECONDS:-2700}" ;;
  *) echo "::error::STEP must be update-book, refresh-library or book-status."; exit 1 ;;
esac
mkdir -p "$OUT"
results="$OUT/results.tsv"; : > "$results"
started_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)

[[ "$BATCH" =~ ^[0-9]+$ ]] && [ "$BATCH" -ge 1 ] || { echo "::error::BATCH must be a number from 1."; exit 1; }
[ "$DRY_RUN" = "true" ] || [ "$DRY_RUN" = "false" ] || { echo "::error::DRY_RUN must be true or false."; exit 1; }
[ "$FORCE" = "true" ] || [ "$FORCE" = "false" ] || { echo "::error::FORCE must be true or false."; exit 1; }

# 1. The books: topic "book" and any of the topics, not archived.
#    "all": every book except those with the topic "sanskrit".
: > "$OUT/books.all"
if [ "$TOPICS" = "all" ]; then
  gh api --paginate "search/repositories?q=topic:book+user:$OWNER+archived:false&per_page=100" \
    --jq '.items[] | select((.topics // []) | index("sanskrit") | not) | .name' >> "$OUT/books.all"
  TOPICS_LABEL="all (except topic sanskrit)"
else
  for topic in $TOPICS; do
    gh api --paginate "search/repositories?q=topic:book+topic:$topic+user:$OWNER+archived:false&per_page=100" \
      --jq '.items[].name' >> "$OUT/books.all"
  done
  TOPICS_LABEL="$TOPICS"
fi
sort -u "$OUT/books.all" > "$OUT/books.txt"
if [ -n "${ONLY:-}" ]; then
  tr ',' '\n' <<<"$ONLY" | tr -d ' \t\r' | sed '/^$/d' | sed "s#^$OWNER/##" | sort > "$OUT/only.txt"
  missing=$(comm -13 "$OUT/books.txt" "$OUT/only.txt" | tr '\n' ' ')
  [ -z "$missing" ] || { echo "::error::Not books with the topic(s) $TOPICS_LABEL (and book): $missing"; exit 1; }
  comm -12 "$OUT/books.txt" "$OUT/only.txt" > "$OUT/books.tmp"; mv "$OUT/books.tmp" "$OUT/books.txt"
fi
total=$(wc -l < "$OUT/books.txt" | tr -d ' ')
[ "$total" -gt 0 ] || { echo "::error::No book repo of $OWNER has the topic 'book' and any of: $TOPICS_LABEL."; exit 1; }
echo "$total book(s) with topic(s) $TOPICS_LABEL. Dry run: $DRY_RUN. $BATCH at a time."

run_title() {  # must match the run-name of the workflow; $1 = repo, or the book list
  local title
  if [ "$STEP" = "refresh-library" ]; then
    title="Refresh library: $1"
    [ "$FORCE" != "true" ] || title="$title [force]"
  elif [ "$STEP" = "book-status" ]; then
    title="Book status: $1"
  else
    title="Update book: $1"
  fi
  [ "$DRY_RUN" != "true" ] || title="$title [dry run]"
  # GitHub cuts a run title longer than 512 characters to 509 plus "...", so a
  # run for many books never matched the full title and the sweep waited for
  # nothing until it "timed out" (2026-11-23: 75 books).
  [ "${#title}" -le 512 ] || title="${title:0:509}..."
  printf '%s' "$title"
}

# Newest run of this workflow with that title, created since the sweep began.
find_run() {  # find_run REPO -> "id<TAB>status<TAB>conclusion<TAB>url", or nothing
  GH_TOKEN="$RUN_TOKEN" gh run list --repo "$PIPELINE_REPO" --workflow "$WORKFLOW" \
    --limit 100 --json databaseId,displayTitle,status,conclusion,url,createdAt 2>/dev/null \
  | jq -r --arg t "$(run_title "$1")" --arg s "$started_at" \
      '[.[] | select(.displayTitle == $t and .createdAt >= $s)] | sort_by(.createdAt) | last
       | if . == null then empty else [.databaseId, .status, (.conclusion // ""), .url] | @tsv end' || true
}

pr_of() {  # this sweep's update-book pull request of a book repo (Update book merges it, so not only open ones)
  gh pr list --repo "$OWNER/$1" --state all --json url,headRefName,createdAt --limit 20 2>/dev/null \
    | jq -r --arg p "$PR_PREFIX" --arg s "$started_at" \
        '[.[] | select((.headRefName | startswith($p)) and .createdAt >= $s)][0].url // ""' || true
}

record() { printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" >> "$results"; }

mapfile -t books < "$OUT/books.txt"

# 2a. Refresh library and Book status: one run for all the books, then wait for it.
if [ "$STEP" = "refresh-library" ] || [ "$STEP" = "book-status" ]; then
  list="${books[*]}"
  if [ "$STEP" = "refresh-library" ]; then
    dispatch=(-f books="$list" -f force="$FORCE" -f dry_run="$DRY_RUN")
  else
    dispatch=(-f repo="$list" -f dry_run="$DRY_RUN")
  fi
  if ! GH_TOKEN="$RUN_TOKEN" gh workflow run "$WORKFLOW" --repo "$PIPELINE_REPO" \
       "${dispatch[@]}" >/dev/null 2>&1; then
    echo "Could not start $WORKFLOW."
    final="not started"; run_url=""
  else
    final="started"; run_url=""; waited=0
    while :; do
      row=$(find_run "$list")
      if [ -n "$row" ]; then
        IFS=$'\t' read -r _id status conclusion run_url <<<"$row"
        if [ "$status" = "completed" ]; then final="${conclusion:-unknown}"; break; fi
      fi
      if [ "$waited" -ge "$WAIT_MAX" ]; then final="timed out"; break; fi
      sleep "$POLL"; waited=$((waited + POLL))
    done
  fi
  for b in "${books[@]}"; do record "$b" "$final" "$run_url" ""; done
  echo "$STEP: $final"
  SKIP_BATCHES=1
fi

# 2b. Update book: start each book's run, then wait for the batch.
i=0
[ -z "${SKIP_BATCHES:-}" ] || i=${#books[@]}
while [ "$i" -lt "${#books[@]}" ]; do
  batch=("${books[@]:i:BATCH}")
  i=$((i + BATCH))
  echo "::group::Batch: ${batch[*]}"
  declare -A state=() url=()
  for b in "${batch[@]}"; do
    if GH_TOKEN="$RUN_TOKEN" gh workflow run "$WORKFLOW" --repo "$PIPELINE_REPO" \
         -f repo="$b" -f dry_run="$DRY_RUN" >/dev/null 2>&1; then
      state[$b]="started"
    else
      state[$b]="not started"
      echo "Could not start $WORKFLOW for $b."
    fi
  done
  waited=0
  while :; do
    pending=0
    for b in "${batch[@]}"; do
      [ "${state[$b]}" = "started" ] || continue
      row=$(find_run "$b")
      if [ -z "$row" ]; then pending=$((pending + 1)); continue; fi
      IFS=$'\t' read -r _id status conclusion run_url <<<"$row"
      url[$b]="$run_url"
      if [ "$status" = "completed" ]; then
        state[$b]="${conclusion:-unknown}"
      else
        pending=$((pending + 1))
      fi
    done
    [ "$pending" -gt 0 ] || break
    if [ "$waited" -ge "$WAIT_MAX" ]; then
      for b in "${batch[@]}"; do
        [ "${state[$b]}" != "started" ] || state[$b]="timed out"
      done
      break
    fi
    sleep "$POLL"; waited=$((waited + POLL))
  done
  for b in "${batch[@]}"; do
    pr=""
    if [ "$DRY_RUN" = "false" ] && [ "${state[$b]}" = "success" ]; then pr=$(pr_of "$b"); fi
    record "$b" "${state[$b]}" "${url[$b]:-}" "$pr"
    echo "$b: ${state[$b]}"
  done
  unset state url
  echo "::endgroup::"
done

# 3. Summary.
ok=$(awk -F'\t' '$2=="success"' "$results" | wc -l | tr -d ' ')
bad=$((total - ok))
{
  label="$STEP"
  if [ "$DRY_RUN" = "true" ]; then echo "### Sweep of topics \`$TOPICS_LABEL\`: $label (dry run)"; else echo "### Sweep of topics \`$TOPICS_LABEL\`: $label"; fi
  echo
  tail=""; [ "$bad" -eq 0 ] || tail=", **$bad** did not"
  echo "**$ok** of **$total** book(s) finished without error$tail."
  if [ "$STEP" = "update-book" ] && [ "$DRY_RUN" = "false" ]; then
    updated=$(awk -F'\t' '$2=="success" && $4!=""' "$results" | wc -l | tr -d ' ')
    echo
    echo "**$updated** book(s) were updated (pull request opened and merged); **$((ok - updated))** needed no change."
  fi
  if [ "$STEP" = "refresh-library" ]; then
    if [ "$DRY_RUN" = "true" ]; then echo "Dry run: the books were built and compared, nothing was uploaded."
    else echo "One Refresh library run covers every book; open it for each book's result."; fi
  elif [ "$STEP" = "book-status" ]; then
    if [ "$DRY_RUN" = "true" ]; then echo "Dry run: the artifact table was worked out, nothing was uploaded. Open the run for each book's counts."
    else echo "One Book status run covers every book and uploaded the artifact table; open it for each book's counts."; fi
  elif [ "$DRY_RUN" = "true" ]; then
    echo "Nothing was changed. Open a run to see the plan, then run the sweep again with dry run off."
  else
    echo "Books with a pull request link were updated; books with \"-\" needed no change (or failed)."
  fi
  echo
  echo "| Book | Result | Run | Pull request |"
  echo "|---|---|---|---|"
  awk -F'\t' -v o="$OWNER" '{
    run = ($3 == "") ? "-" : "[run](" $3 ")";
    pr = ($4 == "") ? "-" : "[PR](" $4 ")";
    printf "| `%s` | %s | %s | %s |\n", $1, $2, run, pr }' "$results"
} > "$OUT/summary.md"
[ "$bad" -eq 0 ]
