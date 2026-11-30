"""Token cost of fixing a violation at edit time (abide block) vs later (commit gate, /ck fix agents).

    python3 stats/tokens.py             # writes real/stats/token_episodes.json, token_cost.csv

Usage is summed per unique assistant message (Claude Code writes one record per content block, all carrying the
message's usage): output, fresh input (input + cache_creation) and cache_read, kept apart.

Early: a block confirmed true -> from the blocked edit's result to the next check of the same file where the rule
is no longer `act`, in the transcript that made the edit (plus any subagent spawned in between).
Late, commit gate: a complete gate output (summary line or parsed JSON) with error/warning findings -> the next
complete gate output in the same transcript; the findings that disappeared are the fixed ones, and the window's
tokens are split evenly over them.
Late, /ck: a fix agent spawned to apply review findings; its whole transcript is the cost (it re-reads, fixes and
re-verifies), split over the findings its prompt lists.
"""

import csv
import json
import pickle
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extract  # noqa: E402

FT = HERE.parent
OUT = FT / "real/stats"
FIX_AGENT_RE = re.compile(r"^(apply|fix|address|implement|verify and fix|#\d+ review fixes).*(/?ck\b|findings|review)", re.I)
NOT_REVIEW_FIX_RE = re.compile(r"expert review|native-review|labels|abide audit", re.I)
COMMIT_STAT_RE = re.compile(r"(\d+) files? changed")

LOCAL_GATE_PREFIX = ("scala.no-var", "scala.no-return", "scala.no-while", "scala.private", "scala.no-local-type",
                     "scala.no-comments", "scala.lambda", "scala.if-paren", "scala.no-final", "scala.no-qualified",
                     "scala.no-nowarn", "scala.no-tuple", "scala.cats-syntax", "scala.default-companion",
                     "scala.scalafmt", "fail-loud.", "iron.", "cats-effect-io.", "fs2.", "laminar.", "waypoint.",
                     "cats.", "types-first.require", "testing.", "cats-mtl", "skunk.", "reuse-first.duration")
STRUCTURAL_GATE = ("server-architecture.", "scala.one-top-level", "types-first.prefer-enum", "factor-out.",
                   "reuse-first.hand-written")
NAMING_GATE = ("scala.action-named-as-participle", "scala.boolean-not-named-as-test", "scala.lambda-rematches")


def rule_type(rule):
    if rule in ("scala-plain-readable-names",) or rule.startswith(NAMING_GATE):
        return "naming"
    if rule in ("server-architecture-service-depends-on-service", "server-architecture-logic-placement") \
            or rule.startswith(STRUCTURAL_GATE):
        return "structural"
    return "local"


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(x.get("text", "") for x in content if isinstance(x, dict))
    return ""


def parse_gate(text):
    """(complete, Counter of (rule, file basename)) for error/warning findings, or None if not gate output."""
    m = re.search(r"compliance-gate: (\d+) error, (\d+) warning", text)
    findings = Counter()
    jstart = text.find('{\n  "version"')
    if jstart >= 0:
        try:
            doc = json.loads(text[jstart:text.rfind("}") + 1])
            for f in doc["findings"]:
                if f.get("severity", "").lower() in ("error", "warning"):
                    findings[(f["rule"], Path(f["file"]).name)] += 1
            return True, findings
        except (json.JSONDecodeError, KeyError):
            pass
    if not m:
        return None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        sev = re.match(r"\s*\[(error|warning)\] ([\w.-]+)", line)
        if sev and i > 0:
            loc = re.match(r"(\S+?\.(?:scala|sc|py|md|conf|ts|js)):\d+", lines[i - 1].strip())
            findings[(sev.group(2), Path(loc.group(1)).name if loc else "?")] += 1
    complete = sum(findings.values()) == int(m.group(1)) + int(m.group(2))
    return complete, findings


def gate_scope(cmd):
    """Which tree and diff a gate run looked at, so a narrower rerun is not mistaken for a fix."""
    diff = re.search(r"--diff[ =](\w+)", cmd)
    root = re.search(r"(?:--project-root[ =]|cd |-C )(\S+)", cmd)
    hook = "commit" if "git commit" in cmd else ""
    return (diff.group(1) if diff else hook or "default", root.group(1).rstrip(";&") if root else "")


def load():
    """Per transcript: message usage, edits, agent spawns, gate outputs; agent id -> transcript."""
    per = {}
    agent_file = {}
    for path in extract.transcript_paths():
        msgs, edits, spawns, gates, uses, commits = {}, [], [], [], {}, []
        sid = None
        for line in open(path):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = sid or d.get("sessionId")
            t = d.get("type")
            if t == "assistant":
                m = d["message"]
                u = m.get("usage") or {}
                mid = m.get("id") or d.get("uuid")
                first = msgs.get(mid, {}).get("at", d.get("timestamp"))
                msgs[mid] = {"at": first, "out": u.get("output_tokens", 0),
                             "fresh": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                             "cache": u.get("cache_read_input_tokens", 0), "model": m.get("model")}
                for x in m.get("content", []):
                    if isinstance(x, dict) and x.get("type") == "tool_use":
                        uses[x["id"]] = (x["name"], x["input"], d.get("timestamp"))
            elif t == "user" and isinstance(d["message"].get("content"), list):
                for x in d["message"]["content"]:
                    if not (isinstance(x, dict) and x.get("type") == "tool_result") or x["tool_use_id"] not in uses:
                        continue
                    name, inp, at = uses[x["tool_use_id"]]
                    tur = d.get("toolUseResult")
                    if name in extract.EDIT_TOOLS and not x.get("is_error"):
                        edits.append({"at": at, "file": inp.get("file_path", "")})
                    elif name == "mcp__serena__serena_repl" and "s.edit" in inp.get("code", ""):
                        edits.append({"at": at, "file": "serena:" + ",".join(re.findall(r"relative_path=(\w+)", inp["code"]))})
                    elif name == "Agent" and isinstance(tur, dict) and tur.get("agentId"):
                        spawns.append({"at": at, "agentId": tur["agentId"], "description": inp.get("description", ""),
                                       "prompt": inp.get("prompt", "")})
                    if name == "Bash" and re.search(r"sed -i|perl -pi|scalafmt|write_text|open\(.*['\"]w['\"]\)|cat > \S+\.scala",
                                                    inp.get("command", "")):
                        edits.append({"at": at, "file": "bash-edit"})
                    if name == "Bash" and "git commit" in inp.get("command", ""):
                        cm = COMMIT_STAT_RE.search(text_of(x.get("content")))
                        if cm:
                            commits.append({"at": at, "files": int(cm.group(1))})
                    if name == "Bash" and "compliance-gate" in (text_of(x.get("content")) + inp.get("command", "")):
                        parsed = parse_gate(text_of(x.get("content")))
                        if parsed:
                            gates.append({"at": d.get("timestamp"), "complete": parsed[0], "findings": parsed[1],
                                          "cmd": inp.get("command", "")[:200], "scope": gate_scope(inp.get("command", ""))})
        stem = Path(path).stem
        per[path] = {"sessionId": sid, "msgs": sorted(msgs.values(), key=lambda m: m["at"] or ""),
                     "edits": edits, "spawns": spawns, "gates": gates,
                     "commits": commits}
        if stem.startswith("agent-"):
            agent_file[stem[6:]] = path
    return per, agent_file


def usage(per, agent_file, path, t0, t1, depth=0):
    tr = per[path]
    tot = Counter()
    for m in tr["msgs"]:
        if m["at"] and t0 < ts(m["at"]) <= t1:
            tot["out"] += m["out"]
            tot["fresh"] += m["fresh"]
            tot["cache"] += m["cache"]
            tot["messages"] += 1
    files = {e["file"] for e in tr["edits"] if t0 < ts(e["at"]) <= t1}
    tot["edits"] += sum(1 for e in tr["edits"] if t0 < ts(e["at"]) <= t1)
    tot["commitFiles"] += sum(c["files"] for c in tr["commits"] if t0 < ts(c["at"]) <= t1)
    for s in tr["spawns"]:
        if t0 < ts(s["at"]) <= t1 and s["agentId"] in agent_file and depth < 2:
            sub, sub_files = usage(per, agent_file, agent_file[s["agentId"]], 0, 1e12, depth + 1)
            tot.update(sub)
            files |= sub_files
            tot["subagents"] += 1
    return tot, files


def early(per, agent_file):
    rows = pickle.load(open(OUT / "checks.pkl", "rb"))
    items = {i["id"]: i for i in map(json.loads, open(OUT / "items.jsonl"))}
    mech = {r["id"]: r for r in map(json.loads, open(OUT / "mech_labels.jsonl"))}
    judg = {r["id"]: r for r in map(json.loads, open(OUT / "judgment_labels.jsonl"))}
    by_session = defaultdict(list)
    for r in rows:
        by_session[r["sessionId"]].append(r)
    out = []
    for r in rows:
        if not (r["blocked"] and r["phase"] == "edit" and r["matched"]):
            continue
        for v in r["verdicts"]:
            if v["band"] != "act":
                continue
            iid = f"{r['idx']}:{v['ruleId']}:{v.get('file') or r['files'][0]}"
            lab = mech.get(iid) or judg.get(iid)
            truth = lab.get("true") if lab else None
            f = r["files"][0]
            nxt = next((x for x in by_session[r["sessionId"]] if x["at"] > r["at"] and f in x["files"]
                        and any(w["ruleId"] == v["ruleId"] and w["band"] != "act" for w in x["verdicts"])), None)
            ep = {"id": iid, "rule": v["ruleId"], "type": rule_type(v["ruleId"]), "true": truth, "at": r["at"],
                  "fixed": nxt is not None, "samePrompt": bool(nxt and nxt["promptId"] == r["promptId"])}
            if nxt and r["transcriptPath"] in per:
                t0 = ts(r["resultAt"] or r["callAt"])
                tot, files = usage(per, agent_file, r["transcriptPath"], t0, ts(nxt["at"]) + 1)
                ep.update(dict(tot))
                ep["files"] = len(files)
                ep["minutes"] = round((ts(nxt["at"]) - t0) / 60, 2)
            out.append(ep)
    return out


def late_gate(per, agent_file):
    out = []
    for path, tr in per.items():
        g = [x for x in tr["gates"] if x["complete"]]
        for i, a in enumerate(g):
            if not a["findings"]:
                continue
            b = next((x for x in g[i + 1:] if x["scope"] == a["scope"]), None)
            if b is None:
                continue
            fixed = a["findings"] - b["findings"]
            n = sum(fixed.values())
            if n == 0:
                continue
            tot, files = usage(per, agent_file, path, ts(a["at"]), ts(b["at"]))
            if tot["edits"] == 0:
                continue
            out.append({"transcript": Path(path).name, "sessionId": tr["sessionId"], "at": a["at"],
                        "fixed": {f"{r}@{fn}": c for (r, fn), c in fixed.items()}, "nFixed": n,
                        "remaining": sum(b["findings"].values()), **dict(tot), "files": len(files),
                        "minutes": round((ts(b["at"]) - ts(a["at"])) / 60, 2)})
    return out


def classify_finding(text):
    t = text.lower()
    if re.search(r"\b(rename|renam|name[sd]?\b|naming|jargon|participle|identifier|vocabulary)", t):
        return "naming"
    if re.search(r"algebra|service|logic trait|placement|layer|sibling|reducer|option.*(stage|mean|encod)|"
                 r"extract|move .* to|split|companion|architecture|one top-level|model.*import", t):
        return "structural"
    return "local"


def late_ck(per, agent_file):
    out = []
    for path, tr in per.items():
        for s in tr["spawns"]:
            if not FIX_AGENT_RE.search(s["description"]) or NOT_REVIEW_FIX_RE.search(s["description"]) \
                    or s["agentId"] not in agent_file:
                continue
            items = [l.strip() for l in s["prompt"].splitlines()
                     if re.match(r"\s*(\d+[.)]|[-*]|#{2,4})\s+\S", l) and len(l.strip()) > 25]
            sub = agent_file[s["agentId"]]
            tot, files = usage(per, agent_file, sub, 0, 1e12)
            types = Counter(classify_finding(i) for i in items) if items else Counter({"unparsed": 1})
            gates = per[sub]["gates"]
            out.append({"transcript": Path(path).name, "agent": s["agentId"], "at": s["at"],
                        "description": s["description"], "nFindings": max(1, len(items)), "types": dict(types),
                        **dict(tot), "files": max(len(files), tot["commitFiles"]), "gateRunsInside": len(gates)})
    return out


def med(xs):
    return statistics.median(xs) if xs else None


def summarise(early_eps, gate_eps, ck_eps):
    rows = []

    def add(phase, typ, eps, per_finding):
        ok = [e for e in eps if "out" in e]
        if not ok:
            rows.append({"phase": phase, "ruleType": typ, "n": 0})
            return
        d = [e.get("nFixed", e.get("nFindings", 1)) if per_finding else 1 for e in ok]
        rows.append({
            "phase": phase, "ruleType": typ, "n": len(ok),
            "median_output": med([e["out"] / k for e, k in zip(ok, d)]),
            "median_fresh_input": med([e["fresh"] / k for e, k in zip(ok, d)]),
            "median_cache_read": med([e["cache"] / k for e, k in zip(ok, d)]),
            "median_tool_edits": med([e.get("edits", 0) / k for e, k in zip(ok, d)]),
            "median_files": med([e.get("files", 0) for e in ok]),
            "median_minutes": med([e.get("minutes", 0) for e in ok if "minutes" in e]),
            "estimate": "yes (<5 samples)" if len(ok) < 5 else "",
        })

    for typ in ("local", "structural", "naming"):
        add("early (abide block, confirmed true, fixed same prompt)", typ,
            [e for e in early_eps if e["type"] == typ and e["true"] and e["samePrompt"]], False)
    # gate episodes: attribute an episode to a type when all its fixed findings share it
    for typ in ("local", "structural", "naming"):
        eps = [e for e in gate_eps if {rule_type(k.split("@")[0]) for k in e["fixed"]} == {typ}]
        add("late (commit gate, per finding)", typ, eps, True)
    add("late (commit gate, per finding)", "mixed", [e for e in gate_eps
                                                     if len({rule_type(k.split('@')[0]) for k in e["fixed"]}) > 1], True)
    for typ in ("local", "structural", "naming"):
        eps = [e for e in ck_eps if set(e["types"]) == {typ}]
        add("late (/ck fix agent, per finding)", typ, eps, True)
    add("late (/ck fix agent, per finding)", "mixed", [e for e in ck_eps if len(e["types"]) > 1 or "unparsed" in e["types"]], True)
    return rows


def main():
    per, agent_file = load()
    early_eps = early(per, agent_file)
    gate_eps = late_gate(per, agent_file)
    ck_eps = late_ck(per, agent_file)
    rows = summarise(early_eps, gate_eps, ck_eps)
    (OUT / "token_episodes.json").write_text(json.dumps({"early": early_eps, "gate": gate_eps, "ck": ck_eps}, indent=1))
    cols = ["phase", "ruleType", "n", "median_output", "median_fresh_input", "median_cache_read", "median_tool_edits",
            "median_files", "median_minutes", "estimate"]
    with open(OUT / "token_cost.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v) if isinstance(v, float) and k != "median_minutes" else v) for k, v in r.items()})
    for r in rows:
        print(r)
    print("early eps", len(early_eps), "gate eps", len(gate_eps), "ck eps", len(ck_eps))


if __name__ == "__main__":
    main()
