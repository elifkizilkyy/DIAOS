# Issue tracker

How the engineering skills (`/to-tickets`, `/to-spec`, `/implement`, ...) work with DIAOS issues.

Issues live in GitHub Issues on **`elifkizilkyy/DIAOS`** and are tracked on Elif's project board
(`users/elifkizilkyy/projects/2`). Use the `gh` CLI. It may not be on `PATH`; on Dellwyn's machine it
is `/opt/homebrew/bin/gh`.

## Writing an issue

Every issue follows the Task form, [`.github/ISSUE_TEMPLATE/task.yml`](../../.github/ISSUE_TEMPLATE/task.yml):

- Title starts with `[Task]: `.
- Body sections, in this order: `### Summary`, `### Tasks` (checkboxes), `### Acceptance criteria`
  (checkboxes), `### Related requirement`, `### Reviewer`, `### Due date`, `### Estimate`.
- Cite requirement IDs (`REQ-F-05`, ...) and failure scenarios (`S1`–`S9`) from
  [`docs/requirements.md`](../requirements.md).
- Estimate is `S (a few hours)`, `M (about a day)` or `L (several days)`. Write `_No response_` for
  an empty optional field.
- For a fix of a known problem, the first task is the "before" measurement in
  [`docs/failure-log.md`](../failure-log.md): baseline first.

Labels and people:

- Exactly one owner label: `owner: dellwyn`, `owner: elif` or `owner: shared`, following the
  ownership in `docs/requirements.md` §5.
- Don't assign anyone unless the user asks.
- Only people with access can add items to Elif's board. If adding fails, say so; don't retry.

## Commands

- **Create:** `gh issue create --repo elifkizilkyy/DIAOS --title "[Task]: ..." --label "owner: ..." --body-file <file>`
- **Read:** `gh issue view <number> --json number,title,body,labels,comments`
- **List:** `gh issue list --state open --json number,title,labels`
- **Comment:** `gh issue comment <number> --body "..."`
- **Labels:** `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Dependencies:** a `**Depends on:** #<n>` line in the Summary, as existing issues do.
- **Close:** comment with the reason first, then `gh issue close <number>`.

## Pull requests

Every PR needs the other person's approval. Never push to `main`. Don't push or open a PR unless
the user asks. External PRs are not treated as requests (no PR triage).

## When a skill says "publish to the issue tracker"

Create a GitHub issue as described above.

## When a skill says "fetch the relevant ticket"

Read it with `gh issue view`.
