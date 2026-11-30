#!/usr/bin/env python3
"""Turn labelled text blocks (see SPEC.md) into kev training records.

    python3 assemble.py 'synthetic/raw/*/part-*.txt' synthetic/all.jsonl
    python3 assemble.py 'synthetic/raw/v5-*/part-*.txt' synthetic/v5-judgment.jsonl --rubric rubric-v5.json

Each record has the state abide sends ({file, diff} for an edit, {files, diff} for a turn) and the rubric's questions
copied verbatim from the rubric (.abide/rubric.json, or --rubric), plus a label. Fine-tuning binds those exact strings,
so they must match. An EDIT block carries either the five v4 keys or the seven v5 keys (v4 + cases + placement).
"""
import argparse, glob, hashlib, json, re
from collections import Counter
from pathlib import Path

RUBRIC = Path(__file__).resolve().parents[2] / ".abide/rubric.json"
KEYS = {
    "fail-loud": "fail-loud-no-silent-fallback",
    "service-dep": "server-architecture-service-depends-on-service",
    "logic": "server-architecture-logic-placement",
    "names": "scala-plain-readable-names",
    "cats": "cats-right-combinator",
    "dup": "factor-out-within-diff-duplication",
    "cases": "types-first-closed-cases",
    "placement": "scala-operation-placement",
    "refined": "types-first-refined-values",
    "signature": "types-first-signature-shape",
    "steps": "scala-readable-steps",
    "effects": "cats-effect-effect-discipline",
    "errors": "server-architecture-errors-and-behaviors",
    "logging": "logging-safe-and-placed",
    "reactive": "laminar-reactive-state",
    "text": "i18n-user-facing-text",
    "tests": "testing-static-expectations",
}
EDIT_KEYS = {"fail-loud", "service-dep", "logic", "names", "cats"}
EDIT_KEYS_V5 = EDIT_KEYS | {"cases", "placement"}
TURN_KEYS = {"dup"}
DIFF_LINE = re.compile(r"^(@@|\+\+\+ |--- | |\+|-)")


SCOPED = None     # {rule id: [compiled scope globs]} when --scoped: ask a question only where abide would
COMPLETE = False  # --complete: every in-scope key must carry a label (new v5 generators)


def scopes(rubric):
    from assemble_mechanical import glob_regex
    return {r["id"]: [glob_regex(g) for g in r["scope"]] for r in json.loads(Path(rubric).read_text())["rules"]}


def questions(rubric):
    rules = {r["id"]: r["check"]["question"] for r in json.loads(Path(rubric).read_text())["rules"]}
    return {rid: {"type": "noul", "instructions": q["instructions"], "criteria": q["criteria"]} for rid, q in rules.items()}


def blocks(text):
    for m in re.finditer(r"^=== (EDIT|TURN)[ \t]*(.*?)\n(.*?)^=== END[ \t]*$", text, re.M | re.S):
        yield m.group(1), m.group(2).strip(), m.group(3)


def parse(kind, path, body):
    lines = body.split("\n")
    labels_line = next((l for l in lines if l.startswith("labels:")), None)
    if labels_line is None: return None, "no labels line"
    labels = {}
    for k, v in re.findall(r"([a-z-]+)\s*=\s*([01])", labels_line): labels[k] = v == "1"
    if SCOPED is None:
        wanted = (EDIT_KEYS, EDIT_KEYS_V5) if kind == "EDIT" else (TURN_KEYS,)
        if set(labels) not in wanted: return None, f"labels {sorted(labels)} not one of {[sorted(w) for w in wanted]}"
    else:
        unknown = set(labels) - set(KEYS)
        if unknown: return None, f"unknown keys {sorted(unknown)}"
        if kind == "TURN" and set(labels) != TURN_KEYS: return None, "a TURN labels exactly dup"
    diff = [l for l in lines if not l.startswith(("labels:", "note:"))]
    while diff and not diff[-1].strip(): diff.pop()
    while diff and not diff[0].strip(): diff.pop(0)
    diff = [l if l else " " for l in diff]   # a blank context line is a single space in a real diff
    if not diff: return None, "empty diff"
    if any(not DIFF_LINE.match(l) for l in diff): return None, "non-diff line"
    if not any(l.startswith("+") and not l.startswith("+++") for l in diff): return None, "nothing added"
    text = "\n".join(diff)
    if kind == "EDIT":
        if not path or not diff[0].startswith("@@"): return None, "edit needs a path and to start with @@"
        state = {"file": path, "diff": text}
    else:
        files = [l[len("+++ b/"):] for l in diff if l.startswith("+++ b/")]
        if not files or not diff[0].startswith("--- a/"): return None, "turn needs ---/+++ file headers"
        state = {"files": files, "diff": text}
    labels = {KEYS[k]: v for k, v in labels.items()}
    if SCOPED is not None and kind == "EDIT":
        in_scope = {rid for rid, scope in SCOPED.items() if rid != KEYS["dup"] and any(g.match(path) for g in scope)}
        if COMPLETE and in_scope - set(labels):
            return None, "in-scope keys not labelled: " + ",".join(sorted(k for k, v in KEYS.items() if v in in_scope - set(labels)))
        labels = {rid: v for rid, v in labels.items() if rid in in_scope}
        if not labels: return None, "no labelled key in scope"
    return (state, labels), None


def main(pattern, out, rubric):
    qs = questions(rubric)
    seen, records, rejected, pos, kinds = set(), [], Counter(), Counter(), Counter()
    for f in sorted(glob.glob(pattern)):
        for kind, path, body in blocks(Path(f).read_text()):
            parsed, why = parse(kind, path, body)
            if why: rejected[why] += 1; continue
            state, labels = parsed
            h = hashlib.sha256(state["diff"].encode()).hexdigest()
            if h in seen: rejected["duplicate diff"] += 1; continue
            seen.add(h)
            kinds[kind] += 1
            for rid, v in labels.items(): pos[rid] += v
            missing = [rid for rid in labels if rid not in qs]
            if missing: raise SystemExit(f"{f}: rubric {rubric} has no question {missing}")
            records.append({"state": state, "questions": {rid: {**qs[rid], "label": v} for rid, v in labels.items()}})
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as w:
        for r in records: w.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(records)} records -> {out}  ({dict(kinds)})")
    print("positives:", {k: pos[v] for k, v in KEYS.items() if v in pos})
    if rejected: print("rejected:", dict(rejected))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pattern"); ap.add_argument("out")
    ap.add_argument("--rubric", default=str(RUBRIC), help="rubric whose question text is copied (default: the live .abide/rubric.json)")
    ap.add_argument("--scoped", action="store_true", help="labels may be any subset of keys; keep only questions in scope for the file")
    ap.add_argument("--complete", action="store_true", help="with --scoped: reject a block missing a label for an in-scope key")
    a = ap.parse_args()
    if a.scoped: SCOPED, COMPLETE = scopes(a.rubric), a.complete
    main(a.pattern, a.out, a.rubric)
