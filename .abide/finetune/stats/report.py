"""Precision tables and same-turn fixes, from the labels; writes the CSVs the report and charts use.

    python3 stats/report.py             # writes real/stats/precision_by_group.csv, precision_by_rule.csv, report.json
"""

import csv
import json
import pickle
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "real/stats"
TRANSCRIPTS_FROM = "2026-10-26"


def wilson(k, n, z=1.96):
    if n == 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return round((c - r) / d, 3), round((c + r) / d, 3)


def main():
    items = [json.loads(l) for l in open(OUT / "items.jsonl")]
    mech = {r["id"]: r for r in map(json.loads, open(OUT / "mech_labels.jsonl"))}
    judg = {r["id"]: r for r in map(json.loads, open(OUT / "judgment_labels.jsonl"))}
    rows = pickle.load(open(OUT / "checks.pkl", "rb"))

    def label(it):
        lab = mech.get(it["id"]) or judg.get(it["id"])
        if not lab or "error" in lab:
            return None
        return lab.get("true")

    # precision per group, act and flag-sample separately; split by transcript era
    table = defaultdict(Counter)
    for it in items:
        lab = label(it)
        key = (it["set"], it["rule"])
        table[key]["verdicts"] += 1
        table[key]["preOct26"] += it["at"] < TRANSCRIPTS_FROM
        if lab is None:
            table[key]["unlabelled"] += 1
        else:
            table[key]["labelled"] += 1
            table[key]["true"] += bool(lab)
            table[key]["hunkOnly"] += it.get("source") == "hunk-only"
    out_rows = []
    for (s, rule), c in sorted(table.items()):
        lo, hi = wilson(c["true"], c["labelled"])
        out_rows.append({"set": s, "group": rule, "kind": "mech" if rule.startswith("mech-") else "judgment",
                         "verdicts": c["verdicts"], "preOct26": c["preOct26"], "labelled": c["labelled"],
                         "true": c["true"], "false": c["labelled"] - c["true"], "unlabelled": c["unlabelled"],
                         "precision": round(c["true"] / c["labelled"], 3) if c["labelled"] else "",
                         "ci95": f"{lo}-{hi}" if lo is not None else "", "hunkOnlyLabels": c["hunkOnly"]})
    for s in ("act", "flag-sample"):
        for kind in ("mech", "judgment", "all"):
            sel = [r for r in out_rows if r["set"] == s and not r["group"].startswith("TOTAL")
                   and (kind == "all" or r["kind"] == kind)]
            k, n = sum(r["true"] for r in sel), sum(r["labelled"] for r in sel)
            lo, hi = wilson(k, n)
            out_rows.append({"set": s, "group": f"TOTAL {kind}", "kind": kind,
                             "verdicts": sum(r["verdicts"] for r in sel), "preOct26": sum(r["preOct26"] for r in sel),
                             "labelled": n, "true": k, "false": n - k,
                             "unlabelled": sum(r["unlabelled"] for r in sel),
                             "precision": round(k / n, 3) if n else "", "ci95": f"{lo}-{hi}" if lo is not None else "",
                             "hunkOnlyLabels": sum(r["hunkOnlyLabels"] for r in sel)})
    for s_ in ("act",):
        for era, test in (("Oct 26+", lambda it: it["at"] >= TRANSCRIPTS_FROM), ("pre-Oct 26", lambda it: it["at"] < TRANSCRIPTS_FROM)):
            for kind in ("mech", "judgment"):
                sel = [it for it in items if it["set"] == s_ and it["kind"] == kind and test(it)]
                labs = [label(it) for it in sel]
                k, n = sum(1 for x in labs if x), sum(1 for x in labs if x is not None)
                lo, hi = wilson(k, n)
                out_rows.append({"set": s_, "group": f"ERA {era} {kind}", "kind": kind, "verdicts": len(sel),
                                 "preOct26": sum(it["at"] < TRANSCRIPTS_FROM for it in sel), "labelled": n, "true": k,
                                 "false": n - k, "unlabelled": len(sel) - n,
                                 "precision": round(k / n, 3) if n else "", "ci95": f"{lo}-{hi}" if lo is not None else "",
                                 "hunkOnlyLabels": sum(it.get("source") == "hunk-only" for it in sel)})
    with open(OUT / "precision_by_group.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)

    # per gate rule, for mechanical acts: which rule fired; false alarms keep the group's name
    by_rule = Counter()
    false_by_group = Counter()
    preexisting_only = Counter()
    for it in items:
        if it["kind"] != "mech" or it["set"] != "act":
            continue
        lab = mech.get(it["id"])
        if not lab or "error" in lab:
            continue
        if lab["true"]:
            for r in lab["fired"]:
                by_rule[(it["rule"], r)] += 1
        else:
            false_by_group[it["rule"]] += 1
            if lab["preexisting"]:
                preexisting_only[it["rule"]] += 1
    with open(OUT / "precision_by_rule.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "gate rule", "true blocks (rule fired on an added line)"])
        for (g, r), n in sorted(by_rule.items(), key=lambda x: (-x[1], x[0])):
            w.writerow([g, r, n])
        for g, n in sorted(false_by_group.items()):
            w.writerow([g, "(none of the group's rules fired on an added line: false alarm)", n])
        for g, n in sorted(preexisting_only.items()):
            w.writerow([g, "(of those, a group rule fired on an untouched line of the file)", n])

    # fixed in the same turn: act on (file, rule), then a later check in the same promptId with that rule clear
    by_session = defaultdict(list)
    for r in rows:
        by_session[r["sessionId"]].append(r)
    same_turn = Counter()
    for it in items:
        if it["set"] != "act":
            continue
        lab = label(it)
        later = [x for x in by_session[it["sessionId"]] if x["at"] > it["at"] and it["file"] in x["files"]]
        cleared = [x for x in later if any(v["ruleId"] == it["rule"] and v["band"] == "clear" for v in x["verdicts"])]
        not_act = [x for x in later if any(v["ruleId"] == it["rule"] and v["band"] != "act" for v in x["verdicts"])]
        same = any(x["promptId"] == it["promptId"] for x in cleared)
        same_turn["acts"] += 1
        same_turn["clearSamePrompt"] += same
        same_turn["clearLaterAnyPrompt"] += bool(cleared)
        same_turn["notActSamePrompt"] += any(x["promptId"] == it["promptId"] for x in not_act)
        if lab:
            same_turn["trueActs"] += 1
            same_turn["trueClearSamePrompt"] += same
            same_turn["trueClearLaterAnyPrompt"] += bool(cleared)
        elif lab is False:
            same_turn["falseActs"] += 1
            same_turn["falseClearSamePrompt"] += same
    # abide-stats' "corrected": block then a non-blocked check of one of the same files, same session
    corrected = 0
    for r in rows:
        if r["blocked"] and r["at"] <= "2026-11-27T21:10:54.312Z":
            corrected += any(x["at"] > r["at"] and not x["blocked"] and set(x["files"]) & set(r["files"])
                             for x in by_session[r["sessionId"]])
    report = {"sameTurn": dict(same_turn), "abideStatsCorrectedAtPlanSnapshot": corrected,
              "precisionRows": out_rows, "byRule": {f"{g}|{r}": n for (g, r), n in by_rule.items()},
              "falseByGroup": dict(false_by_group), "preexistingOnly": dict(preexisting_only)}
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    for r in out_rows:
        if r["group"].startswith(("TOTAL", "ERA")):
            print(r)
    print(dict(same_turn), "corrected@snapshot", corrected)


if __name__ == "__main__":
    main()
