"""Label synthetic examples for the mechanical-rule groups by running the compliance gate on them.

    python3 label_mechanical.py 'synthetic/mech/*/part-*.txt' synthetic/mech.jsonl
    python3 label_mechanical.py --fixtures        # check the labeller against the gate's own fixtures

Input blocks (whole files, so the gate's Scalafix rules can parse them):

    === EDIT                      (one file; === TURN for a whole change over several files)
    note: free text
    --- file: server/src/main/scala/com/acme/Foo.scala
    --- before
    ...file before the change, empty for a new file...
    --- after
    ...file after the change...
    === END

The generator writes no labels. Each example gets its own scratch git repo (the gate's duplication rules compare
across files, so examples must not see each other); the gate runs on it, and a group is 1 when one of its rules
fires on a line the change adds. Rules that aggregate across a file count when the file changed at all.
"""

import difflib
import glob
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPINE = HERE.parent.parent
GATE = SPINE / ".claude/skills/compliance-gate/bin/compliance-gate"
FIXTURES = SPINE / ".claude/skills/compliance-gate/fixtures"
GROUPS = json.loads((HERE / "mechanical-groups.json").read_text())["groups"]
GROUP_OF = {rule: g["id"] for g in GROUPS for rule in g["rules"]}
WHEN_OF = {rule: g["when"] for g in GROUPS for rule in g["rules"]}
AGGREGATED = {"factor-out.repeated-numeric-literal", "factor-out.duplicate-import-block"}
PARALLEL = int(os.environ.get("LABEL_PARALLEL", "6"))
BATCH = int(os.environ.get("LABEL_BATCH", "40"))


def parse_blocks(text):
    blocks, current, file, section = [], None, None, None
    for line in text.splitlines():
        if line.startswith("=== EDIT") or line.startswith("=== TURN"):
            current = {"kind": "edit" if "EDIT" in line else "turn", "note": "", "files": []}
        elif line == "=== END":
            blocks.append(current)
            current = None
        elif current is None:
            continue
        elif line.startswith("note:") and not current["files"]:
            current["note"] = line[5:].strip()
        elif line.startswith("--- file: "):
            file = {"path": line[10:].strip(), "before": [], "after": []}
            current["files"].append(file)
        elif line in ("--- before", "--- after"):
            section = line[4:]
        elif file is not None and section is not None:
            file[section].append(line)
    return blocks


def unified(path, before, after):
    diff = difflib.unified_diff(before, after, f"a/{path}", f"b/{path}", n=3, lineterm="")
    return "\n".join(diff)


def added_lines(before, after):
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    added = set()
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            added.update(range(j1 + 1, j2 + 1))
    return added


def run_gate(block):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        git = lambda *args: subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)
        git("init", "-q")
        for f in block["files"]:
            target = root / f["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            if f["before"]:
                target.write_text("\n".join(f["before"]) + "\n")
        git("add", "-A")
        git("-c", "user.name=label", "-c", "user.email=label@local", "commit", "-q", "--allow-empty", "-m", "before")
        for f in block["files"]:
            (root / f["path"]).write_text("\n".join(f["after"]) + "\n")
        git("add", "-A")
        out = subprocess.run(
            [str(GATE), "--diff", "staged", "--json", "--no-scalafmt", "--project-root", tmp],
            capture_output=True, text=True,
        )
        if not out.stdout.strip().startswith("{"):
            raise RuntimeError(f"gate failed on {[f['path'] for f in block['files']]}: {out.stderr[-500:]}")
        findings = json.loads(out.stdout)["findings"]
        for finding in findings:
            finding["file"] = str(Path(finding["file"]).relative_to(tmp)) if finding["file"].startswith(tmp) else finding["file"]
        return findings


def run_gate_batch(blocks):
    """The gate once over many EDIT examples, each under its own top-level directory of one scratch repo.

    Starting Scalafix (coursier launch + compiling the custom rules) dominates a gate run, so batching is ~20x faster.
    Only safe for EDIT blocks: their groups' rules look at one file at a time. TURN blocks (cross-file duplication)
    keep their own repo. Returns one findings list per block, paths relative to the block's own root.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        git = lambda *args: subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)
        git("init", "-q")
        prefix = lambda k: f"x{k:05d}"
        for k, block in enumerate(blocks):
            for f in block["files"]:
                target = root / prefix(k) / f["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                if f["before"]:
                    target.write_text("\n".join(f["before"]) + "\n")
        git("add", "-A")
        git("-c", "user.name=label", "-c", "user.email=label@local", "commit", "-q", "--allow-empty", "-m", "before")
        for k, block in enumerate(blocks):
            for f in block["files"]:
                (root / prefix(k) / f["path"]).write_text("\n".join(f["after"]) + "\n")
        git("add", "-A")
        out = subprocess.run(
            [str(GATE), "--diff", "staged", "--json", "--no-scalafmt", "--project-root", tmp],
            capture_output=True, text=True,
        )
        if not out.stdout.strip().startswith("{"):
            raise RuntimeError(f"gate failed on a batch of {len(blocks)}: {out.stderr[-500:]}")
        per_block = [[] for _ in blocks]
        cross_file = {r for g in GROUPS if g["when"] == "turn" for r in g["rules"]}   # see each other's files here
        for finding in json.loads(out.stdout)["findings"]:
            if finding["rule"] in cross_file:
                continue
            rel = finding["file"][len(tmp) + 1:] if finding["file"].startswith(tmp) else finding["file"]
            head, _, rest = rel.partition("/")
            if not head.startswith("x") or not head[1:].isdigit():
                raise RuntimeError(f"finding outside any example: {finding}")
            per_block[int(head[1:])].append({**finding, "file": rest})
        return per_block


def label(block, findings=None):
    findings = run_gate(block) if findings is None else findings
    added = {f["path"]: added_lines(f["before"], f["after"]) for f in block["files"]}
    fired = sorted({
        f["rule"] for f in findings
        if f["rule"] in GROUP_OF and f["file"] in added
        and (f["rule"] in AGGREGATED or f["line"] in added[f["file"]])
    })
    groups = {g["id"]: int(any(GROUP_OF[r] == g["id"] for r in fired)) for g in GROUPS}
    files = [f["path"] for f in block["files"]]
    diff = "\n".join(unified(f["path"], f["before"], f["after"]) for f in block["files"])
    state = {"file": files[0], "diff": diff} if block["kind"] == "edit" else {"files": files, "diff": diff}
    return {"kind": block["kind"], "state": state, "labels": groups, "fired": fired, "note": block["note"]}


def label_batch(blocks):
    try:
        per_block = run_gate_batch(blocks)
    except RuntimeError:
        if len(blocks) == 1:
            raise
        half = len(blocks) // 2   # one unparseable example must not cost the batch: bisect down to it
        return label_batch(blocks[:half]) + label_batch(blocks[half:])
    return [label(b, f) for b, f in zip(blocks, per_block)]


def label_all(blocks):
    """Labels in input order. EDIT blocks go through the gate in batches, TURN blocks one repo each."""
    edits = [i for i, b in enumerate(blocks) if b["kind"] == "edit"]
    turns = [i for i, b in enumerate(blocks) if b["kind"] != "edit"]
    chunks = [edits[i:i + BATCH] for i in range(0, len(edits), BATCH)] if BATCH > 1 else [[i] for i in edits]
    results = [None] * len(blocks)
    with ThreadPoolExecutor(PARALLEL) as pool:
        for chunk, labelled in zip(chunks, pool.map(lambda c: label_batch([blocks[i] for i in c]), chunks)):
            for i, r in zip(chunk, labelled):
                results[i] = r
        for i, r in zip(turns, pool.map(lambda i: label(blocks[i]), turns)):
            results[i] = r
    return results


def fixture_base(rule):
    """A realistic directory for a fixture, inside the rule's `paths` (tests, model/ or the frontend)."""
    if GROUP_OF[rule] == "mech-frontend" or rule.startswith("laminar."):
        return "app/src/main/scala/com/acme/ui"
    if rule == "testing.json-string-parsed":
        return "server/src/test/scala/com/acme/core"
    if rule == "server-architecture.model-imports-upper-layer":
        return "server/src/main/scala/com/acme/model"
    return "server/src/main/scala/com/acme/core"


def fixture_blocks():
    """Each fixture as a new file under a realistic path: bad fixtures must fire their rule's group, good ones must not.
    A rule's fixture is either bad.scala/good.scala or bad/ and good/ directories of whole files (file-level rules)."""
    cases = []
    for rule_dir in sorted(FIXTURES.iterdir()):
        rule = rule_dir.name
        if rule not in GROUP_OF:
            continue
        base = fixture_base(rule)
        for name, expected in (("bad", 1), ("good", 0)):
            single = rule_dir / f"{name}.scala"
            sources = [(single, f"{rule.split('.')[-1].title().replace('-', '')}.scala")] if single.exists() else \
                [(f, f.name) for f in sorted((rule_dir / name).glob("*.scala"))]
            for source, target in sources:
                kind = "turn" if WHEN_OF[rule] == "turn" else "edit"   # cross-file rules need a repo of their own
                block = {"kind": kind, "note": f"{rule}/{name}/{source.name}",
                         "files": [{"path": f"{base}/{target}", "before": [], "after": source.read_text().splitlines()}]}
                cases.append((rule, f"{name}/{source.name}", expected, block))
    return cases


def check_fixtures():
    cases = fixture_blocks()
    results = label_all([block for _, _, _, block in cases])
    failures = []
    for (rule, name, expected, _), result in zip(cases, results):
        got = result["labels"][GROUP_OF[rule]]
        if got != expected:
            failures.append(f"{rule}/{name}: expected {GROUP_OF[rule]}={expected}, got {got} (fired {result['fired']})")
    print(f"{len(cases)} fixture cases, {len(failures)} mismatches")
    for failure in failures:
        print("  " + failure)
    return 1 if failures else 0


def main():
    if sys.argv[1:] == ["--fixtures"]:
        sys.exit(check_fixtures())
    pattern, out = sys.argv[1], Path(sys.argv[2])
    blocks = [b for f in sorted(glob.glob(pattern)) for b in parse_blocks(Path(f).read_text())]
    records = label_all(blocks)
    out.write_text("".join(json.dumps(r) + "\n" for r in records))
    positives = {g["id"]: sum(r["labels"][g["id"]] for r in records) for g in GROUPS}
    print(f"{len(records)} examples -> {out}; positives per group: {positives}")


if __name__ == "__main__":
    main()
