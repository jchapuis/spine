#!/usr/bin/env python3
"""Copy the mechanical groups' questions (mechanical-groups.json) into rubric-v5.json, so both say the same words."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
groups = json.loads((HERE / "mechanical-groups.json").read_text())["groups"]
rubric = json.loads((HERE / "rubric-v5.json").read_text())
by_id = {g["id"]: g for g in groups}
for rule in rubric["rules"]:
    g = by_id.pop(rule["id"], None)
    if g:
        rule.update({"text": f"Compliance-gate mechanical rules, checked at {g['when']} time: " + ", ".join(g["rules"]) + ".",
                     "scope": g["scope"], "when": g["when"], "check": {"type": "model", "question": g["question"]}})
if by_id:
    raise SystemExit(f"groups missing from rubric-v5.json: {sorted(by_id)}")
(HERE / "rubric-v5.json").write_text(json.dumps(rubric, indent=2, ensure_ascii=False) + "\n")
print("synced", len(groups), "groups")
