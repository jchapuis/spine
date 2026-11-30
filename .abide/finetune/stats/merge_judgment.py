"""Merge the two blind judgment labellers. Agreement sets the label; a disagreement stays open (true = None).

    python3 stats/merge_judgment.py     # writes real/stats/judgment_labels.jsonl
"""

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "real/stats"
J = OUT / "judgment"


def main():
    index = {x["key"]: x for x in json.loads((J / "index.json").read_text())}
    a = {x["key"]: x for x in map(json.loads, open(J / "labels-A.jsonl"))}
    b = {x["key"]: x for x in map(json.loads, open(J / "labels-B.jsonl"))}
    rows = []
    for key, ix in sorted(index.items()):
        agree = a[key]["label"] == b[key]["label"]
        rows.append({"id": ix["id"], "key": key, "set": ix["set"], "true": a[key]["label"] if agree else None,
                     "agree": agree, "confidence": [a[key]["confidence"], b[key]["confidence"]],
                     "reasonA": a[key]["reason"], "reasonB": b[key]["reason"]})
    (OUT / "judgment_labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"{len(rows)} items, {sum(r['agree'] for r in rows)} agreed, "
          f"{sum(1 for r in rows if r['true'])} true, open: {[r['key'] for r in rows if not r['agree']]}")


if __name__ == "__main__":
    main()
