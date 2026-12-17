#!/usr/bin/env python3
"""Sweep open PRs for CodeRabbit states that are **not** verdicts and each need a recovery action.

A PR can look green while CodeRabbit never actually reviewed its head:

  * **paused** — the series stopped, often with "automatic reviews for this PR after reaching the
    reviewed commit limit. Later commits may go unreviewed while reviews are paused. Comment
    `@coderabbitai resume` to resume automatic reviews". Only a resume restarts it.
  * **paused by the reviewed-commit limit** — same recovery, but it recurs on a branch that keeps
    receiving commits, so expect to resume again after a long fix round.
  * **rate limited** — the bot replies "Rate Limit Exceeded ... didn't process this message" and will
    not retry it. The command has to be re-posted after the reset; a rate-limited reply is not a
    review and not a clean PR.
  * **failed / timed-out check run** — the review itself errored. Read the run output, then
    re-trigger with `@coderabbitai full review`.
  * **"Out of Scope Changes"** — a review-body section of findings that carry no thread, so no count
    and no thread list can see them. They are work: enumerate and close each by name.

Usage:
    python scan_cr_states.py --repo storytold/gridcraft [--author alosslessdev] [--json]
    python scan_cr_states.py --repos storytold/gridcraft,storytold/deckcraft --resume
    python scan_cr_states.py --repo storytold/gridcraft --full-review

`--resume` posts `@coderabbitai resume` on every paused PR (one comment per PR, no retries).
`--full-review` posts `@coderabbitai full review` on PRs whose head has no completed review and is
**not** rate limited; rate-limited PRs are listed with the instruction to re-run after the reset
instead, because posting again before the reset only burns another reply.

Requires `gh` authenticated as the PR author (thread resolution and comments need the author's token).
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prstate  # noqa: E402  (sibling module, vendored in this skill)


def post(repo, pr, body):
    p = subprocess.run(["gh", "pr", "comment", str(pr), "--repo", repo, "--body", body],
                       capture_output=True, text=True, encoding="utf-8")
    return p.returncode == 0


def row_for(repo, pr):
    st = prstate.gather(repo, pr)
    if "error" in st:
        return None
    cr = st["cr"]
    return {
        "repo": repo, "pr": pr, "head": st["head"][:8],
        "review_state": cr.get("review_state"), "paused": bool(cr.get("paused")),
        "commit_limit": bool(cr.get("commit_limit_paused")),
        "rate_limited": bool(cr.get("rate_limited")),
        "cr_failed": cr.get("cr_failed") or [],
        "out_of_scope": cr.get("out_of_scope") or 0,
        "unresolved": len(st.get("unresolved_threads") or []),
        "on_head": bool(cr.get("on_head")),
    }


def main():
    argv = sys.argv[1:]
    if "--repos" in argv:
        repos = argv[argv.index("--repos") + 1].split(",")
    elif "--repo" in argv:
        repos = [argv[argv.index("--repo") + 1]]
    else:
        print(__doc__)
        return 2
    author = argv[argv.index("--author") + 1] if "--author" in argv else "alosslessdev"
    only = int(argv[argv.index("--pr") + 1]) if "--pr" in argv else None
    as_json = "--json" in argv
    do_resume = "--resume" in argv
    do_full = "--full-review" in argv

    rows = []
    for repo in repos:
        nums = [only] if only else [
            p["number"] for p in prstate.paginated(f"repos/{repo}/pulls?state=open&per_page=100")
            if (p.get("user") or {}).get("login") == author
        ]
        for n in nums:
            r = row_for(repo, n)
            if r:
                rows.append(r)

    if as_json:
        print(json.dumps(rows, indent=1))
        return 0

    for repo in repos:
        mine = [r for r in rows if r["repo"] == repo]
        if not mine:
            continue
        print(f"\n# {repo} — {len(mine)} open PRs\n")
        print("| PR | head | state | paused | commit-limit | rate-limited | failed | out-of-scope | unresolved |")
        print("|---|---|---|---|---|---|---|---|---|")
        for r in sorted(mine, key=lambda r: r["pr"]):
            print(f"| #{r['pr']} | {r['head']} | {r['review_state']} | "
                  f"{'yes' if r['paused'] else '—'} | {'yes' if r['commit_limit'] else '—'} | "
                  f"{'yes' if r['rate_limited'] else '—'} | "
                  f"{', '.join(r['cr_failed']) or '—'} | {r['out_of_scope'] or '—'} | {r['unresolved']} |")

    acted = []
    for r in rows:
        if do_resume and r["paused"]:
            ok = post(r["repo"], r["pr"], "@coderabbitai resume")
            time.sleep(8)
            acted.append((r["repo"], r["pr"], "resume", ok))
        elif do_full and not r["paused"] and not r["on_head"] and not r["rate_limited"]:
            ok = post(r["repo"], r["pr"], "@coderabbitai full review")
            time.sleep(8)
            acted.append((r["repo"], r["pr"], "full review", ok))

    for repo, pr, what, ok in acted:
        print(f"  posted '@coderabbitai {what}' on {repo}#{pr}: {'ok' if ok else 'failed'}")
    limited = [r for r in rows if r["rate_limited"]]
    if limited:
        print("\nrate limited — re-run with --full-review after the bot's reset time:")
        for r in limited:
            print(f"  {r['repo']}#{r['pr']} ({r['head']})")
    failed = [r for r in rows if r["cr_failed"]]
    if failed:
        print("\nfailed CodeRabbit check runs — read the run output, then re-trigger a full review:")
        for r in failed:
            print(f"  {r['repo']}#{r['pr']} ({r['head']}): {', '.join(r['cr_failed'])}")
    oos = [r for r in rows if r["out_of_scope"]]
    if oos:
        print("\n'Out of Scope Changes' sections in the review body — enumerate and close by name:")
        for r in oos:
            print(f"  {r['repo']}#{r['pr']} ({r['head']}): {r['out_of_scope']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
