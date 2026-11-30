#!/usr/bin/env python3
"""Build the v5 training data: relabel every mechanical example with the v5 gate groups, add the new data, and split so
that every v4 state keeps its v4 partition.

    python3 build_v5.py label          # gate-label every mechanical source (cached per source in synthetic/v5/)
    python3 build_v5.py split          # records + synthetic/split-v5/{train,calibration,development}.jsonl
    python3 build_v5.py eval           # real/mech-real.txt relabelled for v5 (held out, never trained)
    python3 build_v5.py judgment       # v5 = judgment only: synthetic/split-v5-judgment (see build_judgment_split)

Sources and where they go:
- v4 judgment records (split-v4, questions without the mech- prefix) stay as they are, partition and question text
  included: the old `scala-plain-readable-names` wording stays on those records (its labels were given against it).
- v4 mechanical examples (synthetic/mech/<v4 group>/, synthetic/real-mech/all.txt) are gate-labelled again with the v5
  groups and assembled with the v5 question text; each state goes to the partition it had in split-v4.
- new examples (synthetic/mech/<v5 generator>/, synthetic/raw/v5-*/, synthetic/real-mech/v5.txt) are split 70/15/15 by
  state, like split_data.py.
- hard examples (abide's real verdicts, real/stats/items.jsonl, rebuilt by hard_examples()) go to train, unless their
  state already sits in a v4 partition: it stays there, so a state never appears in two partitions.
A new state that equals a v4 state, a real evaluation state or a hard example's state takes that one's place instead.
Mined real-history hunks played backwards are kept only when a group fires on them (as v4 did) or v4 had them.
"""
import glob
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assemble as judgment          # noqa: E402
import assemble_mechanical as mech   # noqa: E402
import label_mechanical as gate      # noqa: E402
from split_data import dedupe, label_table, state_key   # noqa: E402

SYN = HERE / "synthetic"
CACHE = SYN / "v5"
RUBRIC_V5 = HERE / "rubric-v5.json"
V4_GROUPS = ["mech-fail-loud-unsafe", "mech-fail-loud-boundary", "mech-iron-invariants", "mech-scala-imperative",
             "mech-scala-modifiers", "mech-scala-syntax", "mech-scala-ascriptions", "mech-effects", "mech-duplication",
             "mech-frontend"]
V5_MECH_GENERATORS = ["mech-file-layout", "mech-naming-shape", "mech-library-idioms", "v5-hardneg"]
PARTITIONS = ("train", "calibration", "development")
HARD_SOURCES = {"originalFile", "git-synthetic", "chained-forward", "turn-chain"}   # whole files; not "hunk-only"

SOURCES = {   # name -> (block files, keep only reversed hunks the gate flags)
    "mech-v4": ([f for g in V4_GROUPS for f in sorted(glob.glob(str(SYN / "mech" / g / "part-*.txt")))], False),
    "mech-new": ([f for g in V5_MECH_GENERATORS for f in sorted(glob.glob(str(SYN / "mech" / g / "part-*.txt")))], False),
    "real-v4": ([str(SYN / "real-mech/all.txt")], True),
    "real-new": ([str(SYN / "real-mech/v5.txt")], True),
    "hard": ([str(SYN / "real-mech/hard-v5.txt")], False),
}


def hard_examples():
    """abide's real verdicts (act + sampled flag) as EDIT blocks of whole files, one per distinct change."""
    items = [json.loads(l) for l in open(HERE / "real/stats/items.jsonl")]
    seen, blocks = set(), []
    for it in items:
        if it.get("source") not in HARD_SOURCES or not it["file"].endswith((".scala", ".sc")):
            continue
        key = (it["file"], it["before"], it["after"])
        if key in seen:
            continue
        seen.add(key)
        body = lambda text: "".join(l + "\n" for l in text.splitlines())
        blocks.append(f"=== EDIT\nnote: hard {it['id']}\n--- file: {it['file']}\n--- before\n{body(it['before'])}"
                      f"--- after\n{body(it['after'])}=== END\n")
    (SYN / "real-mech/hard-v5.txt").write_text("".join(blocks))
    return len(blocks)


def label_source(name, force=False):
    files, keep_flagged_reversed = SOURCES[name]
    out = CACHE / f"{name}.jsonl"
    if out.exists() and not force:
        return [json.loads(l) for l in open(out)]
    blocks = [b for f in files for b in gate.parse_blocks(Path(f).read_text())]
    labelled = gate.label_all(blocks)
    for record in labelled:
        record["reversed"] = record["note"].endswith("reversed")
    CACHE.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r) + "\n" for r in labelled))
    print(f"{name}: {len(labelled)} examples from {len(files)} files")
    return labelled


def mech_records(examples):
    out = []
    for example in examples:
        out += mech.records_for(example)
    return out


def partition_of_v4():
    where, judgment_records = {}, {p: [] for p in PARTITIONS}
    for part in PARTITIONS:
        for line in open(SYN / "split-v4" / f"{part}.jsonl"):
            record = json.loads(line)
            where[state_key(record["state"])] = part
            if not any(q.startswith("mech-") for q in record["questions"]):
                judgment_records[part].append(record)
    return where, judgment_records


def held_out_states():
    keys = set()
    for path in [HERE / "real/real.jsonl", *glob.glob(str(HERE / "real/mech-real*records*.jsonl"))]:
        if Path(path).exists():
            keys |= {state_key(json.loads(l)["state"]) for l in open(path) if l.strip()}
    return keys


def split_new(records):
    """70/15/15 by state, decided by the state's hash: the same state lands in the same partition from any source."""
    parts = {p: [] for p in PARTITIONS}
    for r in records:
        bucket = int(state_key(r["state"])[:8], 16) % 100
        parts["development" if bucket < 15 else "calibration" if bucket < 30 else "train"].append(r)
    return parts


def build_split(out_dir):
    v4_where, v4_judgment = partition_of_v4()
    held = held_out_states()
    parts = {p: list(v4_judgment[p]) for p in PARTITIONS}
    origin = Counter()

    def place(records, source, default):
        """default: 'new' (split 70/15/15 later) or 'train'; a v4 state keeps its v4 partition."""
        pending = []
        for r in records:
            key = state_key(r["state"])
            if key in held:
                origin[(source, "dropped: real evaluation state")] += 1
            elif key in v4_where:
                parts[v4_where[key]].append(r); origin[(source, f"v4 {v4_where[key]}")] += 1
            elif default == "train":
                parts["train"].append(r); origin[(source, "train (hard)")] += 1
            else:
                pending.append(r)
        return pending

    new = []
    for name in ("mech-v4", "real-v4", "mech-new", "real-new"):
        examples = label_source(name)
        if name.startswith("real"):
            examples = [e for e in examples if not e["reversed"] or any(e["labels"].values())
                        or any(state_key(r["state"]) in v4_where for r in mech.records_for(e))]
        new += [(name, r) for r in place(mech_records(examples), name, "new")]
    tmp = CACHE / "judgment-v5.jsonl"
    judgment.main(str(SYN / "raw/v5-*/part-*.txt"), str(tmp), str(RUBRIC_V5))
    v5_judgment = [json.loads(l) for l in open(tmp)]
    new += [("judgment-v5", r) for r in place(v5_judgment, "judgment-v5", "new")]
    hard = mech_records(label_source("hard")) + hard_judgment_records()
    place(hard, "hard", "train")
    hard_states = {state_key(r["state"]) for r in hard}

    by_source = defaultdict(list)
    for source, r in new:
        if state_key(r["state"]) in hard_states:   # a hard example trains, so its state never sits in a held-out partition
            parts["train"].append(r); origin[(source, "train (state of a hard example)")] += 1
        else:
            by_source[source].append(r)
    for source, records in by_source.items():
        for p, rs in split_new(records).items():
            parts[p] += rs; origin[(source, f"new {p}")] += len(rs)

    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {"partitions": {}, "origin": {f"{s} -> {d}": n for (s, d), n in sorted(origin.items())}}
    for p in PARTITIONS:
        rows, dupes, conflicts = dedupe(parts[p])
        with open(out_dir / f"{p}.jsonl", "w", encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        summary["partitions"][p] = {"records": len(rows), "duplicates_dropped": dupes, "conflicting_states_dropped": conflicts,
                                    "labels": {q: dict(c) for q, c in sorted(label_table(rows).items())}}
    keys = {p: {state_key(json.loads(l)["state"]) for l in open(out_dir / f"{p}.jsonl")} for p in PARTITIONS}
    leaks = {f"{a}&{b}": len(keys[a] & keys[b]) for a in PARTITIONS for b in PARTITIONS if a < b}
    summary["state_overlap_between_partitions"] = leaks
    lost = {p: len({k for k, q in v4_where.items() if q == p} - keys[p]) for p in PARTITIONS}
    summary["v4_states_missing_from_their_v4_partition"] = lost
    if any(leaks.values()):
        raise SystemExit(f"states shared between partitions: {leaks}")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({"origin": summary["origin"], "records": {p: summary["partitions"][p]["records"] for p in PARTITIONS},
                      "overlap": leaks, "v4 states missing": lost}, indent=1))


def hard_judgment_records():
    """Judgment verdicts both blind labellers agreed on, asked with the v5 question text."""
    questions = judgment.questions(str(RUBRIC_V5))
    items = {json.loads(l)["id"]: json.loads(l) for l in open(HERE / "real/stats/items.jsonl")}
    out = []
    for row in map(json.loads, open(HERE / "real/stats/judgment_labels.jsonl")):
        it = items[row["id"]]
        if not row["agree"] or it.get("source") not in HARD_SOURCES or it["phase"] != "edit":
            continue
        diff = mech.bare_hunks(it["diff"])
        out.append({"state": {"file": it["file"], "diff": diff},
                    "questions": {it["rule"]: {**questions[it["rule"]], "label": bool(row["true"])}}})
    return out


def eval_records():
    blocks = gate.parse_blocks((HERE / "real/mech-real.txt").read_text())
    labelled = gate.label_all(blocks)
    records = mech_records(labelled)
    out = HERE / "real/mech-real-records-v5.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    print(f"{len(records)} held-out mechanical records -> {out}")


def build_judgment_split(out_dir):
    """v5 judgment only: v4 judgment records in their v4 partitions, the v5 blocks (scoped), the blind relabels of
    existing states, and the agreed real verdicts (train). Nothing from real/real.jsonl; every v4 state stays put."""
    v4_where, v4_judgment = partition_of_v4()
    held = held_out_states()
    parts = {p: list(v4_judgment[p]) for p in PARTITIONS}
    origin = Counter()
    tmp = CACHE / "judgment-v5-scoped.jsonl"
    judgment.SCOPED, judgment.COMPLETE = judgment.scopes(str(RUBRIC_V5)), False
    judgment.main(str(SYN / "raw/v5-*/part-*.txt"), str(tmp), str(RUBRIC_V5))
    hard = hard_judgment_records()
    hard_states = {state_key(r["state"]) for r in hard}
    sources = {"v5 blocks": [json.loads(l) for l in open(tmp)],
               "relabel of existing states": [json.loads(l) for l in open(SYN / "relabel-v5/records.jsonl")],
               "real verdicts": hard}
    for source, records in sources.items():
        for r in records:
            key = state_key(r["state"])
            if key in held:
                origin[(source, "dropped: real evaluation state")] += 1; continue
            part = v4_where.get(key) or ("train" if key in hard_states else
                   next(p for p, rs in split_new([r]).items() if rs))
            parts[part].append(r); origin[(source, part + (" (v4 state)" if key in v4_where else ""))] += 1
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {"origin": {f"{s} -> {d}": n for (s, d), n in sorted(origin.items())}, "partitions": {}}
    for p in PARTITIONS:
        rows, dupes, conflicts = dedupe(parts[p])
        with open(out_dir / f"{p}.jsonl", "w", encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        summary["partitions"][p] = {"records": len(rows), "duplicates_dropped": dupes, "conflicting_states_dropped": conflicts,
                                    "labels": {q: dict(c) for q, c in sorted(label_table(rows).items())}}
    keys = {p: {state_key(json.loads(l)["state"]) for l in open(out_dir / f"{p}.jsonl")} for p in PARTITIONS}
    summary["state_overlap_between_partitions"] = {f"{a}&{b}": len(keys[a] & keys[b]) for a in PARTITIONS for b in PARTITIONS if a < b}
    summary["v4_judgment_states_missing"] = {p: len({state_key(r["state"]) for r in v4_judgment[p]} - keys[p]) for p in PARTITIONS}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({k: summary[k] for k in ("origin", "state_overlap_between_partitions", "v4_judgment_states_missing")}, indent=1))
    if any(summary["state_overlap_between_partitions"].values()):
        raise SystemExit("states shared between partitions")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "split"
    if command == "label":
        print(f"{hard_examples()} hard examples -> synthetic/real-mech/hard-v5.txt")
        for name in (sys.argv[2:] or SOURCES):
            label_source(name, force=True)
    elif command == "split":
        build_split(SYN / "split-v5")
    elif command == "judgment":
        build_judgment_split(SYN / "split-v5-judgment")
    elif command == "eval":
        eval_records()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
