"""The verdicts to label: every act verdict, plus a seeded random sample of flag verdicts.

    python3 stats/build_items.py        # reads real/stats/checks.pkl, writes real/stats/items.jsonl

Each item carries the file before and after the checked change. When the transcript could not rebuild the whole file
(the tool result had no originalFile and no neighbouring edit fills it), the file is taken from the gritmaps commit
nearest after the edit that contains the edit's new text, and `before` is that file with the new text swapped back
for the old ("git-synthetic"). Failing that, the edit's own hunk is used alone ("hunk-only").
"""

import difflib
import json
import pickle
import random
import subprocess
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "real/stats"
REPO = HERE.parent.parent.parent / "projects/gritmaps"
FLAG_SAMPLE = 60
SEED = 20261129


def is_mech(rule):
    return rule.startswith("mech-")


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True).stdout


def from_git(rel, at, old, new):
    """The file at the first commit at/after `at` (any ref) that contains `new`; before = same with `old` back."""
    t = int(datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp())
    log = git("log", "--all", "--format=%H %ct", "--", rel).split("\n")
    commits = sorted((int(c), h) for h, c in (l.split() for l in log if l.strip()))
    after_t = [h for c, h in commits if c >= t - 60] + [h for c, h in reversed(commits) if c < t - 60]
    for h in after_t[:40]:
        content = git("show", f"{h}:{rel}")
        if new and new in content:
            return content.replace(new, old, 1), content
    return None


def hunk_only(inp):
    return inp.get("old_string", ""), inp.get("new_string", inp.get("content", ""))


def file_pair(row, verdict):
    """(before, after, source, abs path) for the verdict's file."""
    if row["phase"] == "edit":
        if row.get("after") is not None:
            return row["before"] or "", row["after"], row["source"], row["abs"]
        inp = row["input"]
        old, new = inp.get("old_string", ""), inp.get("new_string", inp.get("content", ""))
        g = from_git(row["files"][0], row["at"], old, new)
        if g:
            return g[0], g[1], "git-synthetic", row["abs"]
        b, a = hunk_only(inp)
        return b, a, "hunk-only", row["abs"]
    f = verdict.get("file") or row["files"][0]
    tf = next((x for x in row.get("turnFiles", []) if x["file"] == f and x["matched"]), None)
    if tf and tf["after"] is not None:
        return tf["before"] or "", tf["after"], "turn-chain", tf["abs"]
    return None


def unified(rel, before, after):
    return "\n".join(difflib.unified_diff(before.splitlines(), after.splitlines(), f"a/{rel}", f"b/{rel}",
                                          n=3, lineterm=""))


def main():
    rows = pickle.load(open(OUT / "checks.pkl", "rb"))
    acts, flags = [], []
    for row in rows:
        for v in row["verdicts"]:
            if v["band"] == "act":
                acts.append((row, v))
            elif v["band"] == "flag":
                flags.append((row, v))
    random.Random(SEED).shuffle(flags)
    sample = [(r, v) for r, v in flags if r["matched"]][:FLAG_SAMPLE]
    items = []
    for band_set, chosen in (("act", acts), ("flag-sample", sample)):
        for row, v in chosen:
            item = {"id": f"{row['idx']}:{v['ruleId']}:{v.get('file') or row['files'][0]}", "set": band_set,
                    "at": row["at"], "phase": row["phase"], "sessionId": row["sessionId"],
                    "promptId": row["promptId"], "rule": v["ruleId"], "kind": "mech" if is_mech(v["ruleId"]) else "judgment",
                    "probability": v["probability"], "band": v["band"], "file": v.get("file") or row["files"][0],
                    "blocked": row["blocked"], "toolUseId": row.get("toolUseId"), "matched": row["matched"]}
            pair = file_pair(row, v) if row["matched"] else None
            if pair:
                before, after, source, abs_path = pair
                item.update({"before": before, "after": after, "source": source, "abs": abs_path,
                             "diff": unified(item["file"], before, after)})
            else:
                item["source"] = None
            items.append(item)
    with open(OUT / "items.jsonl", "w") as fh:
        for it in items:
            fh.write(json.dumps(it) + "\n")
    from collections import Counter
    print(Counter((i["set"], i["kind"], i["source"]) for i in items))


if __name__ == "__main__":
    main()
