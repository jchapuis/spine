"""Volume numbers: checks, verdicts, blocks per group and per ISO week; latency; errors; LOC checked/committed.

    python3 stats/volume.py             # reads events + real/stats/checks.pkl, writes real/stats/volume.json, weekly.csv
"""

import csv
import json
import pickle
import statistics
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
FT = HERE.parent
OUT = FT / "real/stats"
EVENTS = FT.parent.parent / "projects/gritmaps/.abide/events.jsonl"
REPO = FT.parent.parent / "projects/gritmaps"
START, CUTOFF = "2026-10-02T00:00:00Z", "2026-11-27T23:59:59.999Z"
TRANSCRIPTS_FROM = "2026-10-26"
GROUPS = {g["id"]: g["rules"] for g in json.loads((FT / "mechanical-groups.json").read_text())["groups"]}


def week(at):
    y, w, _ = datetime.fromisoformat(at.replace("Z", "+00:00")).isocalendar()
    return f"{y}-W{w:02d}"


def rules_covered(verdicts):
    """Gate rules a check asked about: a mech group counts its rules, a judgment rule counts 1."""
    return sum(len(GROUPS[v["ruleId"]]) if v["ruleId"] in GROUPS else 1 for v in verdicts)


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


def loc_committed():
    out = subprocess.run(["git", "-C", str(REPO), "log", "master", "--no-merges", f"--since={START}",
                          f"--until={CUTOFF[:19]}Z", "--numstat", "--format=@%H %cI", "--", "*.scala", "*.sc"],
                         capture_output=True, text=True, check=True).stdout
    added, deleted, commits, by_week = 0, 0, set(), Counter()
    cur = None
    for line in out.splitlines():
        if line.startswith("@"):
            h, d = line[1:].split()
            cur = week(d)
            commits.add(h)
        elif line.strip():
            a, dl, path = line.split("\t", 2)
            if a == "-" or "/generated/" in path or "src_managed" in path:
                continue
            added += int(a)
            deleted += int(dl)
            by_week[cur] += int(a)
    return {"added": added, "deleted": deleted, "commits": len(commits), "byWeek": dict(by_week)}


def main():
    events = [json.loads(l) for l in open(EVENTS)]
    events = [e for e in events if START <= e["at"] <= CUTOFF]
    checks = [e for e in events if e["kind"] == "check"]
    rows = pickle.load(open(OUT / "checks.pkl", "rb"))

    res = {"window": [START, CUTOFF], "events": dict(Counter(e["kind"] for e in events))}
    res["checks"] = len(checks)
    res["checksByPhase"] = dict(Counter(e["phase"] for e in checks))
    res["checksWithRules"] = sum(1 for e in checks if e["verdicts"])
    res["verdicts"] = sum(len(e["verdicts"]) for e in checks)
    res["blocks"] = sum(e["blocked"] for e in checks)
    res["actVerdicts"] = sum(v["band"] == "act" for e in checks for v in e["verdicts"])
    res["flagVerdicts"] = sum(v["band"] == "flag" for e in checks for v in e["verdicts"])
    lat = [e["latencyMs"] for e in checks if e["verdicts"]]
    res["latencyMs"] = {"median": statistics.median(lat), "p90": pct(lat, 0.9), "n": len(lat),
                        "edit_median": statistics.median([e["latencyMs"] for e in checks if e["verdicts"] and e["phase"] == "edit"])}
    errs = [e for e in events if e["kind"] == "error"]
    res["errors"] = {"n": len(errs), "byCode": dict(Counter(e["code"] for e in errs)),
                     "byDay": dict(Counter(e["at"][:10] for e in errs))}
    skips = [e for e in events if e["kind"] == "skip"]
    res["skips"] = {"n": len(skips), "byReason": dict(Counter(e["reason"][:70] for e in skips).most_common(8))}

    by_group = defaultdict(lambda: Counter())
    for e in checks:
        for v in e["verdicts"]:
            g = by_group[v["ruleId"]]
            g["verdicts"] += 1
            g[v["band"]] += 1
        for r in {v["ruleId"] for v in e["verdicts"] if v["band"] == "act"}:
            by_group[r]["blockedChecks"] += 1
    res["byGroup"] = {k: dict(v) for k, v in sorted(by_group.items())}

    # LOC checked: edit-phase checks that asked at least one rule; lines from the edit's structuredPatch
    edit_rows = [r for r in rows if r["phase"] == "edit" and r["verdicts"]]
    matched = [r for r in edit_rows if r["matched"]]
    loc_exact = sum(r["plus"] or 0 for r in matched)
    line_rule = sum((r["plus"] or 0) * rules_covered(r["verdicts"]) for r in matched)
    unmatched = [r for r in edit_rows if not r["matched"]]
    # unmatched checks (no transcript): estimate lines from the check's input tokens, fitted on matched checks
    pairs = [(r["inputTokens"], r["plus"]) for r in matched if r["inputTokens"] and r["plus"] is not None]
    base = statistics.median(r["inputTokens"] for r in matched if r["inputTokens"] and r["plus"] == 1)
    slope = statistics.median((t - base) / p for t, p in pairs if p >= 5 and t > base)
    est = sum(max(0, (r["inputTokens"] or 0) - base) / slope for r in unmatched)
    est_lr = sum(max(0, (r["inputTokens"] or 0) - base) / slope * rules_covered(r["verdicts"]) for r in unmatched)
    res["loc"] = {
        "editChecksWithRules": len(edit_rows), "matched": len(matched), "unmatched": len(unmatched),
        "unmatchedPreOct26": sum(r["at"] < TRANSCRIPTS_FROM for r in unmatched),
        "checkedExact": loc_exact, "checkedEstimateUnmatched": round(est),
        "tokensPerLineFit": {"baseTokens": base, "tokensPerLine": round(slope, 1)},
        "lineRuleChecksExact": line_rule, "lineRuleChecksEstimateUnmatched": round(est_lr),
        "checkedExactOct26On": sum(r["plus"] or 0 for r in matched if r["at"] >= TRANSCRIPTS_FROM),
        "checkedExactPreOct26": sum(r["plus"] or 0 for r in matched if r["at"] < TRANSCRIPTS_FROM),
        "scalaChecked": sum(r["plus"] or 0 for r in matched if r["files"][0].endswith((".scala", ".sc"))),
    }
    committed = loc_committed()
    res["locCommitted"] = committed
    total_checked = loc_exact + est
    res["coverage"] = {"checkedOverCommitted": round(total_checked / committed["added"], 3)}
    blocks = res["blocks"]
    res["perKloc"] = {"blocksPerKlocChecked": round(blocks / (total_checked / 1000), 2)}

    # weekly table
    wk = defaultdict(Counter)
    for e in checks:
        w = week(e["at"])
        wk[w]["checks"] += 1
        wk[w]["verdicts"] += len(e["verdicts"])
        wk[w]["blocks"] += e["blocked"]
        wk[w]["flags"] += sum(v["band"] == "flag" for v in e["verdicts"])
    for r in matched:
        wk[week(r["at"])]["locChecked"] += r["plus"] or 0
    for r in unmatched:
        wk[week(r["at"])]["locCheckedEstimate"] += round(max(0, (r["inputTokens"] or 0) - base) / slope)
    for w, a in committed["byWeek"].items():
        wk[w]["locCommitted"] += a
    for e in events:
        if e["kind"] == "error":
            wk[week(e["at"])]["errors"] += 1
    cols = ["checks", "verdicts", "blocks", "flags", "errors", "locChecked", "locCheckedEstimate", "locCommitted"]
    with open(OUT / "weekly.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["week", *cols, "partial"])
        for k in sorted(wk):
            w.writerow([k, *[wk[k][c] for c in cols], "yes" if k <= "2026-W43" else ""])
    # per group per week (blocks)
    gw = defaultdict(Counter)
    for e in checks:
        for r in {v["ruleId"] for v in e["verdicts"] if v["band"] == "act"}:
            gw[r][week(e["at"])] += 1
    res["blocksByGroupWeek"] = {k: dict(v) for k, v in gw.items()}
    (OUT / "volume.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("checks", "verdicts", "blocks", "flagVerdicts", "latencyMs", "errors", "loc",
                                          "locCommitted", "coverage", "perKloc")}, indent=1))


if __name__ == "__main__":
    main()
