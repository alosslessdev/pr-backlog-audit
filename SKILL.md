---
name: pr-backlog-audit
description: Audit every open PR by an author for work nobody is tracking — CodeRabbit body-only findings that later reviews stopped counting, CHANGES_REQUESTED reviews, CI that never ran on a fork, unresolved threads, conflicts and unchecked PR checklists. Use before declaring a repo clean, when asked to find unaddressed review comments across PRs, or when a maintainer says a gate was "incomplete or unchecked".
metadata:
  version: "18"
---

# PR backlog audit

"Everything is green" is a claim about *counts*, and counts lie in four specific ways. This skill finds
the work behind them.

## The blind spots

| Blind spot | Why counts miss it | Evidence you need |
|---|---|---|
| **Body-only findings** (outside-diff, additional/unverified) | they carry no thread; a later review that only sees changed files drops them from its totals | the finding, plus a comment naming a fixing commit, or a change to that path after it was raised |
| **Human review state** | `CHANGES_REQUESTED` is not a CodeRabbit count; an old `APPROVED` predates your last push | `reviewDecision` and each review's state |
| **Absent CI** | on a fork PR the workflows sit in `action_required`, `gh pr checks` lists only the bot, and the combined status is `pending` because *nothing ran* | workflow-run conclusions, `check-suites`, and the empty `/statuses` (`total_count: 0`); `gh api repos/O/R --jq .permissions` tells you whether approval is even yours to give |
| **Paused CodeRabbit series** | a paused series never restarts itself: no review will ever land, so every count freezes at its last value | check-run title `Review paused`/`Skipped`, or "reviews paused" in the bot's summary; `cr.review_state == "paused"` |
| **Paused by the reviewed-commit limit** | CodeRabbit says "automatic reviews for this PR after reaching the reviewed commit limit. Later commits may go unreviewed while reviews are paused. Comment `@coderabbitai resume` to resume automatic reviews" — every count freezes and later commits are never reviewed | `cr.commit_limit_paused` plus the pause blocker in `prstate.py`; recover with `@coderabbitai resume`, then one `full review` |
| **Rate-limited command** | the bot answers "Rate Limit Exceeded … didn't process this message" and will not retry it, so a resume/full-review request silently does nothing and the PR keeps its old counts | `cr.rate_limited` plus a blocker; re-post the **same** command once after the reset time in the reply — never in a burst |
| **Failed / timed-out CodeRabbit check run** | the review itself errored, so no verdict exists for the head while the check looks "finished" | `cr.cr_failed` plus a blocker; read the run output (`gh api repos/O/R/commits/<sha>/check-runs`), then re-trigger with `@coderabbitai full review` |
| **"Out of Scope Changes"** | a review-body section of findings that carry no thread, so no count and no thread list can see it | `cr.out_of_scope` plus a blocker; enumerate the items and close each by name with a commit or `file:line` evidence |
| **Other review bots (e.g. `autocraft-bot`)** | a second bot posts reviews/comments with blocking and non-blocking defects; `cr.*` counts ignore it and `human_scan.py` filters `[bot]` logins out of the human queue; AutoCraft re-reviews on push and can take up to 60 min | identify the login from the PR's reviews/comments; `prstate.py` reports it in `other_bots` with `on_head` and a blocker; every defect is work — fix/refute, reply, resolve its threads, and re-request its review after pushes until it has no open findings. A PR may be called clean only when AutoCraft posted a review with nothing left to address **or** has not reviewed within 60 min of the last push, and CodeRabbit/CI/human reviews are also clean |
| **CodeRabbit arms in several message shapes** | besides inline threads and outside-diff/additional, findings arrive as `Review comments that did not fit the review summary for <sha> (part k/n)` issue comments, collapsed review-body `Major/Minor comments: N` blocks, and `Actionable comments posted (N)` reviews; each round can add more | `scripts/collect_cr_findings.py` enumerates them (additive to `prstate.py`/`audit_prs.py`); iterate each round to zero, never treat a later "0 counts" review as clearing an earlier overflow part |
| **Failed pre-merge checks** | the review body carries `**Failed pre-merge checks (N)**` bullets (`Linked Issues check`, `Out of Scope Changes check`, `Title check`, `Description check`, ...) or an HTML `Pre-merge checks` summary with `alt="Failed"` nested summaries; no thread, absent from the counts | `scripts/audit_cr_open.py` extracts them as `pre_merge` from the on-head review body; fix the PR body/title/issue link/out-of-scope diff (or justify with evidence), reply on the PR, re-run CodeRabbit and confirm the check passes — never leave a failed pre-merge check unaddressed |
| **Architecture Findings (review body, no thread)** | a `#### Architecture Findings` section with `<!-- actionable-architecture-row:start/end -->` rows has no thread and is absent from actionable/outside-diff/additional counts; lost across fix rounds | `scripts/audit_cr_open.py` extracts every row (severity + description) from the on-head review body; fix with tests or refute with `file:line`, close each by name in a PR ledger comment |
| **Disputed / re-raised bot replies** | CodeRabbit comments saying it is "not marking this as resolved", "the issue remains", "still reproduces", "still not fixed" stay open even when the thread is resolved or counts are zero | `scripts/audit_cr_open.py` scans CodeRabbit replies (analysis chains stripped) for these phrases; every hit is an open finding until answered with a commit or evidence |
| **Pending checks** | `pending` is not green; only `completed/success` (or `skipped` by design) is | `check-runs` on the head, per name |
| **Split-finding follow-ups** | a review can show `Major comments: N` while only a few are inline; the rest sit in issue comments titled `Review comments that did not fit the review summary for <sha> (part k/n)` | run `scripts/collect_cr_findings.py --repo OWNER/NAME --pr N`; it is additive to the old outside-diff/additional parser |
| **Collapsed overflow findings** | CodeRabbit moves findings that do not fit its summary into issue comments titled "Review comments that did not fit the review summary" and a review-body `Major comments: N` block; `audit_prs.py` only parses outside-diff/additional, so these PRs show 0 | read the latest CodeRabbit review body and those issue comments; every Major/Critical is work until verified |
| **Resolved-but-unfixed threads** | `isResolved` is a UI state, not a code state: a thread can be resolved with no code change and then disappears from every unresolved count | read the cited lines on the current head and keep a ledger keyed by finding id/path |
| **Unanswered human reviews** | a reviewer's notes are a work list, not a status; a review with no author reply after it is untended | `human_scan.py` — human events per PR vs the author's latest comment |
| **Unchecked PR checklist** | a maintainer's gate ("run `cargo xtask ci` end to end, tick the checklist") lives in the template, not in CI | the body's `- [ ]` items |
| **Conflicted PR runs nothing** | GitHub builds no synthetic merge ref for a `CONFLICTING` PR, so `pull_request` workflows are never created — `gh pr checks` is empty and "no failures" is vacuous | `gh api repos/O/R/actions/runs?head_sha=<sha>` (empty = never ran) plus `gh pr view N --json mergeable` |
| **A check that runs but declines** | the SonarCloud workflow finishes `success` while its log says `SONAR_TOKEN is not available (e.g. a fork pull request); skipping SonarCloud scan`; the app check then shows a number pinned to an older SHA | the workflow log line and the analysis commit — a "%" measured five commits back says nothing about this head |
| **A verdict still in flight** | `review_state: in_progress`/`none` means no verdict exists on the head; every count belongs to an older head | `cr.review_state` plus the check-run status; wait with `wait_verdict.py` |
| **A verdict that lands after you report** | CodeRabbit can publish seconds after a PR was declared clean, so a remembered "0 findings" is stale the moment it is written | the verdict's timestamp vs your last push; re-read state for the exact SHA you are naming |

## Timeline

The scan is a snapshot: seconds to minutes per repository. Clearing what it finds is not. Each fix
creates a head; each head needs a gate run, a CodeRabbit verdict and a human reply, so a batch can
take **up to ~200 hours** with [pr-review-loop](https://github.com/alosslessdev/pr-review-loop).
Treat every audit as a snapshot and re-run it after the last push; never report a repo clean from a
scan taken before the final head.

## Resume paused series first

A paused series blocks everything downstream — in a stack, one pause can freeze every PR at once.

```bash
python scripts/resume_paused.py --repos storytold/gridcraft,storytold/deckcraft   # --dry-run first
```

It posts `@coderabbitai resume` on each paused PR, then one `@coderabbitai full review` where the head
still has no completed review. Confirm the bot answers "Reviews resumed"; a "wait N minutes" answer
means the chat quota is exhausted — run it again later rather than retrying in a burst.

A push or a merge of `main` does not unpause the series. Re-check `review_state` after every new head;
`wait_verdict.py` exits 3 on a paused head instead of waiting out its budget.

## CodeRabbit states that are not verdicts

Four states make a PR look settled while CodeRabbit never reviewed its head. Sweep them before
declaring anything clean:

```bash
python scripts/scan_cr_states.py --repo storytold/gridcraft              # table, read-only
python scripts/scan_cr_states.py --repos storytold/gridcraft,storytold/deckcraft --resume
python scripts/scan_cr_states.py --repo storytold/gridcraft --full-review
```

| State | What it means | Recovery |
|---|---|---|
| paused | the series stopped; no review will ever land | `@coderabbitai resume`, wait for "Reviews resumed", then one `@coderabbitai full review` |
| paused by the reviewed-commit limit | same, but it recurs on a branch that keeps receiving commits | same recovery; expect to resume again after a long fix round |
| rate limited | the bot did **not** process the command and will not retry it | re-post the same command **once** after the reset time in its reply; a rate-limited reply is not a verdict |
| failed / timed-out check run | the review errored | read the run output, then re-trigger one `full review` |
| "Out of Scope Changes" section | findings with no thread | enumerate and close each by name (commit or `file:line`) |

`--resume` posts one resume comment per paused PR and never retries; `--full-review` posts one
`full review` on heads with no completed review that are **not** rate limited, and lists the
rate-limited ones with the instruction to re-run after the reset. Both need the author's account
(`gh auth switch --user <author>`), because a foreign token cannot resume a series or resolve threads.

## Run it

Authenticate as the PR's author first: `gh auth switch --user <author>` and confirm
`gh api user --jq .login` prints the author. The switch is global to the host, so a subagent can
change it under you; a wrong account changes author-filtered results and cannot resume a series or
resolve the author's threads.

```bash
python scripts/audit_prs.py --repos storytold/gridcraft,storytold/deckcraft,storytold/wordcraft
python scripts/audit_prs.py --repo storytold/gridcraft --pr 3606      # one PR, full detail
python scripts/audit_prs.py --repo storytold/gridcraft --json         # machine-readable
```

Output per repo: a table of PRs with their blockers and the number of unaddressed findings, then a
list of findings that need a code check, each with the path, severity and when it was raised.

Finding statuses:

| status | meaning | action |
|---|---|---|
| `answered-with-commit` | a later comment names the path and a commit | spot-check the commit, then done |
| `answered` | a later comment names the path or the finding's title | read the answer; if it only explains, verify the code |
| `likely` | the path changed after the finding, with no comment | read the code — a change may not be the fix |
| `needs-review` | no evidence at all | the defect is probably still there |

## Delegate fixes: at least one subagent per PR

The audit is read-only and may run in the parent; the fixes are not. When the audit finds work, spawn
**at least one subagent per PR** and let each subagent own its PR end to end: fix the findings, run
the proving tests, commit, push, answer every thread/review, and report the new head SHA. The parent
does not edit a branch a subagent owns; it coordinates the shared review slot (one outstanding
CodeRabbit `full review` per repository), build locks, and the re-audit after the last push. A
subagent's "done" is a claim, not a measurement — re-run `audit_prs.py` on the new heads.
Builds follow `pr-review-loop`'s `references/build-cache-and-disk.md`: one target dir per worktree,
on an internal solid-state volume (`lsblk -o NAME,ROTA`; `ROTA=1` is rotational), never a shared
`CARGO_TARGET_DIR` across branches and never a rotational/USB disk such as `/dev/sda`. Use
`sccache` via `RUSTC_WRAPPER` with `CARGO_INCREMENTAL=0`, so deleting a target or switching worktrees
does not force a cold rebuild. If a step needs root, ask the machine owner to approve it
(`pkexec <command>`).

## Architecture findings and disputed bot replies

Two categories of CodeRabbit work survive every normal count:

```bash
python scripts/audit_cr_open.py --repos storytold/gridcraft,storytold/deckcraft,storytold/wordcraft
python scripts/audit_cr_open.py --repo storytold/gridcraft --pr 5180 --json
```

- **Architecture Findings** live in the review body under `#### Architecture Findings`, one
  `<!-- actionable-architecture-row:start -->` … `:end` block per finding (severity comment + long
  `<div>` text — sometimes without a `<summary>` title). They have no thread and no count. Read the
  latest on-head review body, fix or refute each with `file:line` evidence, and close each by name
  in a PR-comment ledger.
- **Disputed / still-open replies** are CodeRabbit comments that say it is *not marking this as
  resolved*, the issue *remains*, *still reproduces*, *still not fixed*, etc. The script strips the
  bot's `<details>` analysis chains before matching. A resolved thread with such a reply, or zero
  counts over it, is still an open finding: answer with a fixing commit or evidence.

Any PR with a non-zero `arch`, `disputed`, `threads`, `outside-diff`, `additional` or
`out-of-scope` column is a PR whose review loop must be restarted — spawn one subagent per PR
(`pr-review-loop`), have it close each listed item by name, and re-run this audit after the last
push. Do not declare a repo clean while any PR still carries an architecture row or a disputed
reply.

## Triage

1. **`needs-review` and `likely` first.** For each, open the code at the current head and decide:
   fixed (reply with the commit that did it), or not fixed (implement it).
2. **Blockers next**, in the order a maintainer will hit them: conflicts → `CHANGES_REQUESTED` →
   absent CI → failing checks → unchecked checklist → unresolved threads.
3. **Reply where the reviewer will see it.** A body-only finding has no thread: answer in a PR comment
   naming the commit. A blocking review gets a reply **to that review**, naming the reviewer, with the
   commands and per-step results.
4. **Re-run after fixing.** The point is a truthful zero, not a quieter table.

## What "done" looks like

Done = every GitHub check on the head green (gate, CodeRabbit, SonarCloud; `skipped` fine, `pending`
not) **and** CodeRabbit clean on that head: all actionable / outside-diff / additional addressed, none
new after the last review, reviews unpaused, all threads resolved; nitpicks ignored. Plus every human
review answered.

**A PR whose review is still in flight is not clean.** `cr.review_state` must be `final` on the
**current** head; `in_progress`, `none`, `pending`, and `paused` are wait states. Before reporting a
repo clean, run the waiter (20,000-iteration budget) and re-audit the head it wakes on:

```bash
python scripts/wait_verdict.py --repos storytold/gridcraft,storytold/deckcraft
```

- No `needs-review` or `likely` rows left for the PRs you audited.
- No `CHANGES_REQUESTED` review left unanswered; the checklist matches what actually ran.
- **CI is a gate, not a footnote.** A PR with a failed or pending check on its current head is not
  clean; list it as an open blocker. Either make every workflow run on that head green, or state that
  CI never ran (`action_required`/fork) **and** attach the full local gate transcript. Absent or
  stale CI is never reported as green.
- 0 unresolved threads, 0 actionable/outside-diff/additional on the head, mergeable.
- No PR left in `in_progress`, `pending`, `none`, or `paused` — a timeout there is not a pass.

## Notes

- The audit is only as good as its evidence check. `likely` exists because a file changing is not the
  same as the finding being fixed; treat it as a prompt to read, never as a pass.
- `answered` can be an agent answering "fixed in <sha> for a different file" — check the path matches.
- The latest CodeRabbit review can hide findings in collapsed sections. Read its `Major comments: N` /
  `Minor comments: N` blocks and every issue comment titled "Review comments that did not fit the
  review summary"; the counts in `prstate.py` do not include them.
- A resolved review thread is not a fixed finding. The audit counts unresolved threads, so it cannot
  see a defect left in a resolved one; re-read the cited code before calling a PR clean.
- This skill is the audit half of the loop; for driving a single PR to the stop condition, use
  `pr-review-loop`. The two share `scripts/prstate.py` (vendored copy).
- An audit of findings is a snapshot; "clean" is not. If any PR is `in_progress`, run
  `scripts/wait_verdict.py` (20,000-iteration budget) and re-audit the head it wakes on. Re-run the
  audit after a fix round or before reporting a repo as clean.
