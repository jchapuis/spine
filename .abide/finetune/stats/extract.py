"""Match abide checks to the edits that triggered them, from the Claude Code transcripts.

    python3 stats/extract.py            # writes real/stats/checks.jsonl and real/stats/file_states.pkl

Each check in projects/gritmaps/.abide/events.jsonl (up to CUTOFF) is matched to its tool call:
  - edit phase: the Edit/Write/MultiEdit tool result in the same session (main transcript or a subagent's), whose
    file ends with the event's file, closest before `at`. A PostToolUse hook attachment naming the toolUseID wins.
  - turn phase: every edit of the event's files within the same promptId, chained into one before/after per file.
Edit results carry `originalFile`, so the full file before and after is rebuilt without touching the repo.
Real code stays under real/ (gitignored).
"""

import glob
import json
import os
import pickle
import re
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
FINETUNE = HERE.parent
OUT = FINETUNE / "real/stats"
EVENTS = FINETUNE.parent.parent / "projects/gritmaps/.abide/events.jsonl"
TRANSCRIPTS = Path.home() / ".claude-perso/projects/-Users-jchapuis-Seafile-spine-projects-gritmaps"
# Seafile deleted most subagents/ dirs from the synced library; the client's local recycle bin still holds them.
RECYCLE_BIN = Path.home() / ".seafile-client/seafile/recycle-bin"
CUTOFF = "2026-11-27T23:59:59.999Z"
EDIT_TOOLS = {"Edit", "Write", "MultiEdit"}
MATCH_WINDOW_S = 30


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def rel_path(abs_path):
    m = re.search(r"/projects/gritmaps/(?:\.claude/worktrees/[^/]+/)?(.*)$", abs_path)
    return m.group(1) if m else None


def apply_edit(original, old, new, replace_all):
    if original is None:
        return None
    if old == "":
        return new
    if old not in original:
        return None
    return original.replace(old, new) if replace_all else original.replace(old, new, 1)


def after_of(name, inp, tur):
    """File content after the tool ran, rebuilt from the result's originalFile."""
    if not isinstance(tur, dict):
        return None, None
    before = tur.get("originalFile")
    if name == "Write":
        return before, inp.get("content")
    if name == "Edit":
        return before, apply_edit(before, inp.get("old_string", ""), inp.get("new_string", ""), inp.get("replace_all", False))
    if name == "MultiEdit":
        cur = before
        for e in inp.get("edits", []):
            cur = apply_edit(cur, e.get("old_string", ""), e.get("new_string", ""), e.get("replace_all", False))
        return before, cur
    return None, None


def patch_counts(tur):
    """Lines added/removed, from the result's structuredPatch (present even when originalFile is not)."""
    if not isinstance(tur, dict):
        return None, None
    if tur.get("type") == "create" and tur.get("content") is not None:
        return len(tur["content"].splitlines()), 0
    patch = tur.get("structuredPatch")
    if patch is None:
        return None, None
    lines = [l for h in patch for l in h.get("lines", [])]
    return sum(l.startswith("+") for l in lines), sum(l.startswith("-") for l in lines)


def reconstruct(sessions):
    """Fill missing before/after by chaining edits of the same absolute path, checked by string containment."""
    by_path = defaultdict(list)
    for s in sessions.values():
        for e in s["edits"]:
            if not e["isError"]:
                by_path[e["abs"]].append(e)
    changed = True
    while changed:
        changed = False
        for edits in by_path.values():
            edits.sort(key=lambda e: e["callAt"] or "")
            for prev, cur in zip(edits, edits[1:]):
                if cur["after"] is None and prev["after"] is not None and cur["tool"] != "Write":
                    _, after = after_of(cur["tool"], cur["input"], {"originalFile": prev["after"]})
                    if after is not None:
                        cur["before"], cur["after"], cur["source"] = prev["after"], after, "chained-forward"
                        changed = True
                if prev["after"] is None and cur["before"] is not None and cur["source"] == "originalFile":
                    new = prev["input"].get("new_string") or prev["input"].get("content") or ""
                    if new in cur["before"]:
                        prev["after"], prev["source"] = cur["before"], "chained-backward"
                        changed = True
                if cur["tool"] == "Write" and cur["after"] is None and cur["input"].get("content") is not None:
                    cur["after"], cur["source"] = cur["input"]["content"], "write-content"
                    changed = True


def transcript_paths():
    """Live transcripts, plus recycle-bin copies of files no longer live (largest copy of each wins)."""
    best = {}
    for path in glob.glob(str(TRANSCRIPTS / "**/*.jsonl"), recursive=True):
        best[Path(path).name] = (float("inf"), path)
    for path in glob.glob(str(RECYCLE_BIN / "**/*.jsonl"), recursive=True):
        size = os.path.getsize(path)
        name = Path(path).name
        if name not in best or best[name][0] < size:
            best[name] = (size, path)
    return sorted(p for _, p in best.values())


def load_transcripts():
    """Per session: edit calls and PostToolUse hook attachments, in result order."""
    sessions = defaultdict(lambda: {"edits": [], "hooks": {}, "files": set()})
    seen = set()
    for path in transcript_paths():
        agent = Path(path).stem if "/subagents/" in path else "main"
        uses = {}
        for line in open(path):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = d.get("sessionId")
            if not sid:
                continue
            t = d.get("type")
            if t == "assistant":
                for x in d["message"].get("content", []):
                    if isinstance(x, dict) and x.get("type") == "tool_use":
                        uses[x["id"]] = (x["name"], x["input"], d.get("timestamp"))
            elif t == "user" and isinstance(d["message"].get("content"), list):
                for x in d["message"]["content"]:
                    if not (isinstance(x, dict) and x.get("type") == "tool_result"):
                        continue
                    u = uses.get(x["tool_use_id"])
                    if not u or u[0] not in EDIT_TOOLS or x["tool_use_id"] in seen:
                        continue
                    seen.add(x["tool_use_id"])
                    name, inp, call_ts = u
                    fp = inp.get("file_path", "")
                    rp = rel_path(fp)
                    if rp is None:
                        continue
                    tur = d.get("toolUseResult")
                    before, after = after_of(name, inp, tur)
                    plus, minus = patch_counts(tur)
                    sessions[sid]["edits"].append({
                        "plus": plus, "minus": minus, "source": "originalFile" if after is not None else None,
                        "toolUseId": x["tool_use_id"], "tool": name, "abs": fp, "rel": rp, "agent": agent,
                        "transcript": path, "callAt": call_ts, "resultAt": d.get("timestamp"),
                        "promptId": d.get("promptId"), "isError": bool(x.get("is_error")),
                        "before": before, "after": after, "input": inp,
                    })
            elif t == "attachment":
                a = d.get("attachment", {})
                if a.get("hookEvent") == "PostToolUse" and a.get("toolUseID"):
                    txt = json.dumps(a)
                    if "Abide" in txt:
                        sessions[sid]["hooks"].setdefault(a["toolUseID"], []).append(
                            {"type": a.get("type"), "at": d.get("timestamp"), "text": txt[:3000]})
            sessions[sid]["files"].add(path)
    for s in sessions.values():
        s["edits"].sort(key=lambda e: e["callAt"] or "")
    reconstruct(sessions)
    return sessions


def match_edit_event(ev, sess, taken):
    """The check starts ~0.1-0.3 s after the tool call (PostToolUse runs before the result is written)."""
    f = ev["files"][0]
    t = ts(ev["at"])
    cands = [e for e in sess["edits"] if e["rel"] == f and not e["isError"] and e["callAt"]
             and e["toolUseId"] not in taken and -2 <= t - ts(e["callAt"]) <= MATCH_WINDOW_S]
    if not cands:
        return None, 0
    hooked = [e for e in cands if e["toolUseId"] in sess["hooks"]
              and any(abs(ts(h["at"]) - t) < 10 for h in sess["hooks"][e["toolUseId"]])]
    if len(hooked) == 1:
        return hooked[0], 1
    # several edits of one file sent in one message share a timestamp and are checked in order: take the earliest
    close = sorted((e for e in cands if -2 <= t - ts(e["callAt"]) <= 3), key=lambda e: e["callAt"])
    if close:
        same = [e for e in close if e["callAt"] == close[0]["callAt"]]
        return close[0], len(set(e["callAt"] for e in close))
    cands.sort(key=lambda e: abs(t - ts(e["callAt"]) - 0.2))
    return cands[0], len(cands)


def match_turn_event(ev, sess):
    """before = first edit's originalFile in the prompt, after = last edit's rebuilt content."""
    out = []
    t = ts(ev["at"])
    for f in ev["files"]:
        es = [e for e in sess["edits"] if e["rel"] == f and e["promptId"] == ev.get("promptId")
              and not e["isError"] and e["resultAt"] and ts(e["resultAt"]) <= t + 2]
        if not es:
            out.append({"file": f, "matched": False})
            continue
        out.append({"file": f, "matched": True, "before": es[0]["before"], "after": es[-1]["after"],
                    "toolUseIds": [e["toolUseId"] for e in es], "agent": es[-1]["agent"], "abs": es[-1]["abs"]})
    return out


def main():
    events = [json.loads(l) for l in open(EVENTS)]
    events = [e for e in events if e["at"] <= CUTOFF]
    events.sort(key=lambda e: e["at"])
    sessions = load_transcripts()
    rows = []
    taken = set()
    stats = defaultdict(int)
    for i, ev in enumerate(events):
        if ev["kind"] != "check":
            continue
        row = {"idx": i, "at": ev["at"], "phase": ev["phase"], "sessionId": ev["sessionId"],
               "promptId": ev.get("promptId"), "files": ev["files"], "blocked": ev["blocked"],
               "verdicts": ev["verdicts"], "latencyMs": ev["latencyMs"], "inputTokens": ev.get("usage", {}).get("inputTokens"),
               "rules": ev.get("rules"), "transcript": ev["sessionId"] in sessions}
        sess = sessions.get(ev["sessionId"])
        if sess and ev["phase"] == "edit":
            m, n = match_edit_event(ev, sess, taken)
            if m:
                taken.add(m["toolUseId"])
                row.update({"matched": True, "ambiguous": n > 1, "toolUseId": m["toolUseId"], "tool": m["tool"],
                            "abs": m["abs"], "agent": m["agent"], "transcriptPath": m["transcript"],
                            "before": m["before"], "after": m["after"], "input": m["input"],
                            "resultAt": m["resultAt"], "callAt": m["callAt"], "plus": m["plus"],
                            "minus": m["minus"], "source": m["source"], "editPromptId": m["promptId"]})
            else:
                row["matched"] = False
        elif sess and ev["phase"] == "turn":
            row["turnFiles"] = match_turn_event(ev, sess)
            row["matched"] = any(x["matched"] for x in row["turnFiles"])
        else:
            row["matched"] = False
        stats[(ev["phase"], ev["at"] >= "2026-10-26", row["transcript"], row["matched"])] += 1
        rows.append(row)
    with open(OUT / "checks.pkl", "wb") as fh:
        pickle.dump(rows, fh)
    with open(OUT / "sessions.pkl", "wb") as fh:
        pickle.dump({k: {"edits": v["edits"], "hooks": v["hooks"], "files": sorted(v["files"])}
                     for k, v in sessions.items()}, fh)
    for k, v in sorted(stats.items()):
        print(k, v)


if __name__ == "__main__":
    main()
