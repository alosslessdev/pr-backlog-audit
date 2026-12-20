#!/usr/bin/env python3
"""Audit open PRs for CodeRabbit work that counts and threads do not show.

Three things escape the normal counts and keep a PR "looking clean":

  * **Architecture Findings** — a `#### Architecture Findings` section in the review body whose
    rows are delimited by `<!-- actionable-architecture-row:start -->` … `:end`. They have no
    thread, are not counted in actionable/outside-diff/additional, and are easy to lose.
  * **Disputed / re-raised replies** — CodeRabbit comments (review replies or issue comments) that
    say it is *not marking a finding as resolved*, that something is *still not fixed*, *still
    reproduces*, *remains unresolved*, etc. A bot reply saying a finding stays open is an open
    finding even when the thread is resolved or the counts are zero.
  * **Open body-only sections** — Outside diff range comments, Additional comments, Out of Scope
    Changes, and unresolved review threads (from prstate.py).

For every open PR by the author it prints a row per repo; any non-zero field means the PR's
review loop should be restarted (one subagent per PR, per pr-review-loop).

Usage:
    python audit_cr_open.py --repos storytold/gridcraft,storytold/deckcraft,storytold/wordcraft
    python audit_cr_open.py --repo storytold/gridcraft --pr 5180
    python audit_cr_open.py --repos storytold/gridcraft --json
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prstate  # noqa: E402  (sibling module, vendored in this skill)

CR_LOGINS = ("coderabbitai", "coderabbitai[bot]")
ARCH_ROW = re.compile(
    r"<!--\s*actionable-architecture-row:start\s*-->(.*?)<!--\s*actionable-architecture-row:end\s*-->",
    re.S,
)
ARCH_SEV = re.compile(r"<!--\s*severity:(\w+)\s*-->", re.I)
SUMMARY = re.compile(r"<summary>(.*?)</summary>", re.S)
DIV = re.compile(r"<div>(.*?)</div>", re.S)
PREMERGE = re.compile(r"pre[\s-]*merge\s+checks", re.I)
PREMERGE_FAILED = re.compile(r"Failed\s+pre[\s-]*merge\s+checks?(?:\s*\((\d+)\))?", re.I)

# Phrases CodeRabbit uses when it refuses to close a finding or says the fix did not land.
DISPUTE = re.compile(
    r"(?:not|won'?t|will not|cannot|can'?t)\s+(?:be\s+)?mark(?:ing)?\s+(?:this|it|the\s+\w+)?\s*as\s+resolved"
    r"|(?:not|still not|isn'?t|is not)\s+(?:been\s+)?(?:resolved|fixed|addressed|closed)\b"
    r"|(?:remains?|still)\s+(?:unresolved|open|broken|unfixed|failing|reproduc\w*|present)\b"
    r"|still\s+(?:not\s+)?(?:fails?|reproduces?|broken|missing|present|an?\s+(?:issue|problem|risk))"
    r"|i(?:'m| am)\s+not\s+marking"
    r"|(?:did|does)\s+not\s+(?:fix|address|resolve)\b"
    r"|still\s+needs?\s+(?:to\s+be\s+)?(?:fixed|addressed|resolved)"
    r"|(?:fix|change)\s+(?:was|is|isn'?t|is not)\s+(?:incomplete|missing|incorrect|wrong)",
    re.I,
)


def strip_html(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def architecture_findings(body):
    """Extract rows from a `#### Architecture Findings` section (if any)."""
    if not body:
        return []
    out = []
    # Restrict to the section when the heading is present.
    m = re.search(r"####\s*Architecture\s+Findings(.*?)(?:\n####\s|\Z)", body, re.S | re.I)
    seg = m.group(1) if m else body
    if m is None and "actionable-architecture-row" not in body:
        return []
    for row in ARCH_ROW.findall(seg):
        sev = ARCH_SEV.search(row)
        title_m = SUMMARY.search(row)
        title = strip_html(title_m.group(1)) if title_m else ""
        # The summary starts with the badge image alt text and a "·"; keep what follows it.
        if "·" in title:
            title = title.split("·", 1)[1].strip()
        div_m = DIV.search(row)
        text = strip_html(div_m.group(1)) if div_m else ""
        if not title:
            title = text[:160]
        out.append({"severity": (sev.group(1).lower() if sev else "unknown"),
                    "title": title, "text": text[:1200]})
    if not out and m is not None:
        # Plain bullet form without row markers.
        for line in seg.splitlines():
            t = strip_html(line).lstrip("-*• ").strip()
            if len(t) > 20:
                out.append({"severity": "unknown", "title": t[:200], "text": t[:1200]})
    return out


def pre_merge_checks(bodies):
    """Failed CodeRabbit pre-merge checks from review bodies.

    CodeRabbit reports pre-merge checks in two shapes:
      * plain markdown: `**Failed pre-merge checks (N)**` followed by bullet lines like `- Linked Issues check`;
      * HTML: a `Pre-merge checks` summary whose nested summaries carry `alt="Failed"` and the
        check name (e.g. `Linked Issues check`, `Out of Scope Changes check`, `Title check`).
    Both are returned as [{"name": ...}], deduplicated.
    """
    names, seen = [], set()

    def add(n):
        n = re.sub(r"\s+", " ", n or "").strip(" `*_-—·:;,.")
        if not n or n.lower() in seen:
            return
        if len(n) > 80:
            n = n[:80].rstrip()
        seen.add(n.lower())
        names.append({"name": n})

    for body in bodies:
        if not body or not PREMERGE.search(body):
            continue
        # 1) Markdown bullet form.
        for m in PREMERGE_FAILED.finditer(body):
            tail = body[m.end():m.end() + 1200]
            seg = re.split(r"\n\s*\n", tail.lstrip("*\n \t"), maxsplit=1)[0]
            for n in re.findall(r"^\s*[-*]\s*`?([^`\n]+?)`?\s*$", seg, re.M):
                add(n)
        # 2) HTML summary form: nested <details><summary> containing Failed alt/title.
        start = PREMERGE.search(body).start()
        seg = body[start:]
        for sm in re.finditer(r"<summary>(.*?)</summary>", seg, re.S):
            raw = sm.group(1)
            if not re.search(r'(?:alt|title)="Failed"|>\s*Failed\b', raw, re.I):
                continue
            txt = strip_html(raw)
            # Drop the "Failed" badge and badge alt, keep the check name.
            txt = re.sub(r"\bFailed\b", " ", txt, flags=re.I)
            txt = re.sub(r"\s+", " ", txt).strip()
            if txt and ("check" in txt.lower() or txt.lower() in ("rate limit", "merge conflict")):
                # "Pre-merge checks ... 1" is the outer summary, not a check name.
                if "pre-merge" not in txt.lower():
                    add(txt)
    return names


def cr_comments(repo, pr):
    """All CodeRabbit issue comments and review comments (cumulative, with URLs)."""
    out = []
    for c in prstate.paginated(f"repos/{repo}/issues/{pr}/comments?per_page=100"):
        login = (c.get("user") or {}).get("login")
        if login in CR_LOGINS:
            out.append({"kind": "issue", "author": login, "at": c.get("created_at"),
                        "url": c.get("html_url"), "path": "", "line": None,
                        "body": c.get("body") or ""})
    for c in prstate.paginated(f"repos/{repo}/pulls/{pr}/comments?per_page=100"):
        login = (c.get("user") or {}).get("login")
        if login in CR_LOGINS:
            out.append({"kind": "review", "author": login, "at": c.get("created_at"),
                        "url": c.get("html_url"), "path": c.get("path"),
                        "line": c.get("line") or c.get("original_line"),
                        "body": c.get("body") or ""})
    return out


def disputed_replies(comments, limit=25):
    """CodeRabbit comments that say a finding is not resolved. Most recent first."""
    hits = []
    ordered = sorted(comments, key=lambda c: c.get("at") or "", reverse=True)
    seen_lines = set()
    for c in ordered:
        body = c.get("body") or ""
        # CodeRabbit puts its analysis tool output in <details>…</details>; never match prose
        # inside the analysis chain or a script dump.
        prose = re.sub(r"<details>.*?</details>", " ", body, flags=re.S | re.I)
        if "Analysis chain" in body or "Script executed" in body:
            prose = re.sub(r"Analysis chain.*?(?=\n\n|$)", " ", prose, flags=re.S | re.I)
        prose = re.sub(r"```.*?```", " ", prose, flags=re.S)
        if not DISPUTE.search(prose):
            continue
        # Collapse repeated identical dispute text on the same path/line.
        m = DISPUTE.search(prose)
        key = (c.get("path"), c.get("line"), m.group(0).lower() if m else "")
        if key in seen_lines:
            continue
        seen_lines.add(key)
        txt = strip_html(prose)
        hits.append({"at": c.get("at"), "kind": c.get("kind"), "path": c.get("path"),
                     "line": c.get("line"), "url": c.get("url"),
                     "snippet": txt[:300]})
        if len(hits) >= limit:
            break
    return hits


def audit_pr(repo, pr):
    st = prstate.gather(repo, pr)
    if "error" in st:
        return None
    head = st["head"]
    reviews = [r for r in prstate.paginated(f"repos/{repo}/pulls/{pr}/reviews?per_page=100")
               if (r.get("user") or {}).get("login") in CR_LOGINS]
    on_head = [r for r in reviews if r.get("commit_id") == head]
    newest = max(reviews, key=lambda r: r.get("submitted_at") or "") if reviews else None
    # Prefer the current head's reviews; fall back to the newest review body.
    bodies = [r.get("body") or "" for r in (on_head or ([newest] if newest else []))]
    arch = []
    for b in bodies:
        arch.extend(architecture_findings(b))
    # Body-only counts from newest reviews (outside-diff, additional, out-of-scope).
    blob = "\n".join(bodies)
    outside = sum(int(x) for x in re.findall(r"Outside diff range comments \((\d+)\)", blob))
    additional = sum(int(x) for x in re.findall(r"Additional comments:\s*(\d+)", blob))
    oos = len(re.findall(r"Out of Scope Changes", blob, re.I))
    pre_merge = pre_merge_checks(bodies)
    comments = cr_comments(repo, pr)
    disputed = disputed_replies(comments)
    unresolved = st.get("unresolved_threads") or []
    # Unresolved threads whose latest message is a dispute also count here.
    return {
        "repo": repo, "pr": pr, "head": head[:9],
        "review_state": st["cr"].get("review_state"),
        "on_head": st["cr"].get("on_head"),
        "unresolved_threads": len(unresolved),
        "architecture": arch,
        "architecture_count": len(arch),
        "disputed": disputed,
        "disputed_count": len(disputed),
        "outside_diff": outside,
        "additional": additional,
        "out_of_scope": oos,
        "pre_merge": pre_merge,
        "pre_merge_count": len(pre_merge),
        "needs_restart": bool(arch or disputed or unresolved or outside or additional or pre_merge),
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

    rows = []
    for repo in repos:
        nums = [only] if only else [
            p["number"] for p in prstate.paginated(f"repos/{repo}/pulls?state=open&per_page=100")
            if (p.get("user") or {}).get("login") == author
        ]
        for n in nums:
            r = audit_pr(repo, n)
            if r:
                rows.append(r)

    if as_json:
        print(json.dumps(rows, indent=1))
        return 0

    for repo in repos:
        mine = [r for r in rows if r["repo"] == repo]
        if not mine:
            continue
        bad = [r for r in mine if r["needs_restart"]]
        print(f"\n# {repo} — {len(mine)} open PRs, {len(bad)} need loop (re)start\n")
        print("| PR | head | cr state | threads | arch | disputed | outside-diff | additional | out-of-scope | pre-merge |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for r in sorted(mine, key=lambda r: r["pr"]):
            mark = "" if r["needs_restart"] else " (clean)"
            print(f"| #{r['pr']} | {r['head']} | {r['review_state']}{mark} | {r['unresolved_threads'] or '—'} | "
                  f"{r['architecture_count'] or '—'} | {r['disputed_count'] or '—'} | "
                  f"{r['outside_diff'] or '—'} | {r['additional'] or '—'} | {r['out_of_scope'] or '—'} | "
                  f"{r.get('pre_merge_count') or '—'} |")
        details = [r for r in mine if r["needs_restart"]]
        if details:
            print("\n## PRs to (re)start\n")
            for r in sorted(details, key=lambda r: r["pr"]):
                bits = []
                if r["unresolved_threads"]:
                    bits.append(f"{r['unresolved_threads']} unresolved thread(s)")
                if r["architecture_count"]:
                    bits.append(f"{r['architecture_count']} architecture finding(s)")
                if r["disputed_count"]:
                    bits.append(f"{r['disputed_count']} disputed/still-open reply(ies)")
                if r["outside_diff"]:
                    bits.append(f"{r['outside_diff']} outside-diff")
                if r["additional"]:
                    bits.append(f"{r['additional']} additional")
                if r.get("pre_merge_count"):
                    bits.append(f"{r['pre_merge_count']} failed pre-merge check(s)")
                print(f"- **#{r['pr']}** ({r['head']}): " + "; ".join(bits))
                for pm in r.get("pre_merge", [])[:8]:
                    print(f"    pre-merge: {pm['name']}")
                for a in r["architecture"][:6]:
                    print(f"    arch [{a['severity']}]: {a['title'][:140]}")
                for d in r["disputed"][:4]:
                    loc = f" {d['path']}:{d['line']}" if d["path"] else ""
                    print(f"    disputed{loc} ({d['at']}): {d['snippet'][:140]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
