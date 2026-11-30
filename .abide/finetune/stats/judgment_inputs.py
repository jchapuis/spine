"""Blind inputs for the judgment labellers: the rule's question and the change, never the model's verdict.

    python3 stats/judgment_inputs.py    # writes real/stats/judgment/items.md (+ index.json, kept from labellers)
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "real/stats/judgment"
RUBRIC = json.loads((HERE.parent.parent / "rubric.json").read_text())
QUESTIONS = {r["id"]: r["check"]["question"] for r in RUBRIC["rules"]}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    items = [json.loads(l) for l in open(HERE.parent / "real/stats/items.jsonl")]
    chosen = [i for i in items if i["kind"] == "judgment" and i.get("diff")]
    # mix acts and flags so the order reveals nothing
    chosen.sort(key=lambda i: i["id"].split(":")[0][::-1])
    index, parts = [], []
    for n, it in enumerate(chosen, 1):
        q = QUESTIONS[it["rule"]]
        key = f"J{n:02d}"
        index.append({"key": key, "id": it["id"], "set": it["set"], "probability": it["probability"]})
        parts.append(
            f"## {key}\n\nRule question: {q['instructions']}\n\n"
            f"- true when: {q['criteria']['true']}\n- false when: {q['criteria']['false']}\n\n"
            f"Change ({'whole turn' if it['phase'] == 'turn' else 'one edit'}) to `{it['file']}`:\n\n"
            f"```diff\n{it['diff']}\n```\n")
    (OUT / "items.md").write_text("\n".join(parts))
    (OUT / "index.json").write_text(json.dumps(index, indent=1))
    print(len(chosen), "items")


if __name__ == "__main__":
    main()
