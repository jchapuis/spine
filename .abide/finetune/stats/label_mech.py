"""Ground truth for mechanical verdicts: rerun the compliance gate on the checked file.

    python3 stats/label_mech.py         # reads real/stats/items.jsonl, writes real/stats/mech_labels.jsonl

Uses label_mechanical.run_gate (scratch git repo, before committed, after staged). An item is a true catch when a rule
of its group fires on a line the change added (or, for the aggregated rules, anywhere in the changed file). Rules of
the group that fire only on lines the change did not touch are recorded as `preexisting` and do not count as a catch.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import label_mechanical as lm  # noqa: E402

OUT = HERE.parent / "real/stats"
GROUP_RULES = {g["id"]: set(g["rules"]) for g in lm.GROUPS}


def label(item):
    before, after = item["before"].splitlines(), item["after"].splitlines()
    block = {"kind": "edit", "note": item["id"], "files": [{"path": item["file"], "before": before, "after": after}]}
    try:
        findings = lm.run_gate(block)
    except Exception as exc:  # the gate refusing a file is itself a result worth reporting
        return {"id": item["id"], "error": str(exc)[-400:]}
    added = lm.added_lines(before, after)
    rules = GROUP_RULES[item["rule"]]
    mine = [f for f in findings if f["file"] == item["file"]]
    on_added = sorted({f["rule"] for f in mine if f["rule"] in rules
                       and (f["rule"] in lm.AGGREGATED or f["line"] in added)})
    preexisting = sorted({f["rule"] for f in mine if f["rule"] in rules} - set(on_added))
    other_groups = sorted({f["rule"] for f in mine if f["rule"] in lm.GROUP_OF and f["rule"] not in rules
                           and (f["rule"] in lm.AGGREGATED or f["line"] in added)})
    return {"id": item["id"], "true": bool(on_added), "fired": on_added, "preexisting": preexisting,
            "otherGroupsOnAdded": other_groups, "addedLines": len(added),
            "findingLines": [(f["rule"], f["line"]) for f in mine if f["rule"] in rules]}


def main():
    items = [json.loads(l) for l in open(OUT / "items.jsonl")]
    todo = [i for i in items if i["kind"] == "mech" and i.get("after") is not None and i["file"].endswith((".scala", ".sc"))]
    skipped = [i["id"] for i in items if i["kind"] == "mech" and i not in todo]
    with ThreadPoolExecutor(lm.PARALLEL) as pool:
        results = list(pool.map(label, todo))
    with open(OUT / "mech_labels.jsonl", "w") as fh:
        for r in results:
            fh.write(json.dumps(r) + "\n")
    print(f"{len(results)} labelled, {sum(1 for r in results if r.get('true'))} true, "
          f"{sum(1 for r in results if 'error' in r)} gate errors, {len(skipped)} not labellable: {skipped}")


if __name__ == "__main__":
    main()
