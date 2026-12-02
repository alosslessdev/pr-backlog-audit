# pr-backlog-audit

An agent skill that audits every open pull request by an author for work nobody is tracking:

- **CodeRabbit body-only findings** (outside-diff, additional/unverified) that a later review stopped
  counting while the defect stayed in the code;
- **`CHANGES_REQUESTED` reviews** — blocking even when every count is zero;
- **CI that never ran** on a fork PR (`action_required`, empty commit status, `pending` combined
  status);
- **Paused CodeRabbit series**, which never restart themselves and freeze every count at its last
  value;
- **in-flight verdicts** (`in_progress`/`none`), where no count belongs to the current head at all;
- unresolved threads, failing **and pending** checks, and unchecked items in the PR template.

Conflicts with the base branch are deliberately not audited: in a fast-moving repository a branch goes
dirty within hours, so a conflict is expected state, not untended work.

The audit half of [pr-review-loop](https://github.com/alosslessdev/pr-review-loop); that skill drives
a single PR to its stop condition, this one finds what is still open across a repo.

## Install

```bash
git clone https://github.com/<owner>/pr-backlog-audit.git
cp -r pr-backlog-audit ~/.agents/skills/pr-backlog-audit     # or .claude/skills/pr-backlog-audit
```

Requires `gh`, authenticated for the host you target.

## Run

Authenticate as the author first (`gh auth switch --user <author>`; confirm `gh api user`). The
switch is global, so another agent can change it under you, and a different account cannot resume or
resolve that author's PRs.

```bash
python scripts/audit_prs.py --repos storytold/gridcraft,storytold/deckcraft,storytold/wordcraft
python scripts/audit_prs.py --repo storytold/gridcraft --pr 3606
python scripts/audit_prs.py --repo storytold/gridcraft --json
```

Output: per repo, a table of open PRs with blockers and unaddressed-finding counts, then the findings
that need a code check.

## Timeline

The audit itself is a snapshot: seconds to minutes per repository. The work it finds is not. Each
fix creates a new head, and each head needs a full gate run, a CodeRabbit verdict and a human reply;
[pr-review-loop](https://github.com/alosslessdev/pr-review-loop) drives that, and a batch can take
**up to ~200 hours**. Re-run the audit after each fix round, and never report a repository clean from
an audit taken before the last push. A push or a merge of `main` does not unpause a CodeRabbit series:
resume it before waiting on a verdict.

## Why it exists

A real case: a Major performance finding ("limit gallery texture work to visible thumbnails") was
raised as an outside-diff comment. It has no thread, so the next review — which only looked at the
changed files — reported **0 outside-diff findings**. The PR looked clean, the code was unchanged, and
"the latest review says 0" was read as proof. That is the failure this audit detects mechanically:

| status | meaning |
|---|---|
| `answered-with-commit` | a later comment names the path and a commit |
| `answered` | a later comment names the path or the finding's title |
| `likely` | the path changed after the finding, with no comment — read the code |
| `needs-review` | no evidence at all; the defect is probably still there |

## Contents

| Path | What |
|---|---|
| `SKILL.md` | the four blind spots, the statuses, the triage order |
| `scripts/audit_prs.py` | the audit itself (per-PR blockers + body-only findings with evidence) |
| `scripts/prstate.py` | one-PR state: findings, threads, review decision, checklist, absent CI, review state, blockers |
| `scripts/resume_paused.py` | resume PRs whose CodeRabbit review series is paused |
| `scripts/wait_verdict.py` | wait until CodeRabbit is `final` on each head (20,000-iteration budget) |
| `scripts/human_scan.py` | PRs whose human reviews/comments were never answered |

## Licence

MIT.
