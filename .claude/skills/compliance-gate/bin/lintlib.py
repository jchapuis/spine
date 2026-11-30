"""What edit-lint and turn-check share: where an edit landed, which lines it added, and the gate run on those files.

The list of files a session edited lives outside every repository, in one file per session, because a session can
edit several repositories (the spine and a project under it) and their worktrees. Each line is
`<checkout>\t<path>\t<HEAD at that edit>`: the earliest HEAD per checkout is the turn's base, so the review still sees
the turn's changes after the agent commits them.
"""
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

GATE = Path(__file__).resolve().parent / "compliance-gate"
CODE_SUFFIXES = (".scala", ".sc")
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "compliance-gate" / "edited-files"


class GateFailure(Exception):
    pass


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)


def checkout_of(path):
    toplevel = git(path if path.is_dir() else path.parent, "rev-parse", "--show-toplevel").stdout.strip()
    return Path(toplevel) if toplevel else None


def edited_file(payload):
    """The file a Claude Code or serena edit names; serena's relative_path is against its project, the session's repo."""
    tool_input = payload.get("tool_input") or {}
    cwd = Path(payload.get("cwd") or ".")
    path = tool_input.get("file_path") or tool_input.get("path")
    if path:
        return Path(path).resolve()
    relative = tool_input.get("relative_path")
    if not relative:
        return None
    from_cwd = (cwd / relative).resolve()
    root = checkout_of(cwd)
    return from_cwd if from_cwd.exists() or root is None else (root / relative).resolve()


def added_lines(root, relative):
    """Line numbers the working tree adds to this file against HEAD; None (every line counts) when git has no HEAD
    version of it: a file it does not track yet, or a repository with no commit."""
    if git(root, "cat-file", "-e", f"HEAD:{relative}").returncode != 0:
        return None
    lines = set()
    diff = git(root, "diff", "-U0", "HEAD", "--", relative).stdout
    for hunk in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", diff, re.M):
        start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
        lines.update(range(start, start + count))
    return lines


def lint(root, files, with_scalafix):
    """Gate findings (error or warning) on the lines the working tree adds to these files."""
    command = [str(GATE), "--json", "--diff", "workdir", "--no-scalafmt", "--project-root", str(root), "--files", ",".join(files)]
    out = subprocess.run(command + ([] if with_scalafix else ["--no-scalafix"]), capture_output=True, text=True)
    if not out.stdout.strip().startswith("{"):
        raise GateFailure(f"compliance-gate exited {out.returncode} with no report: {out.stderr.strip()[-300:]}")
    added = {f: added_lines(root, f) for f in files}
    findings = []
    for finding in json.loads(out.stdout)["findings"]:
        path = Path(finding["file"])
        relative = str(path.resolve().relative_to(root.resolve())) if path.is_absolute() else str(path)
        lines = added.get(relative)
        if finding["severity"].lower() in ("error", "warning") and (lines is None or finding["line"] in lines):
            findings.append({**finding, "file": relative})
    return findings


def described(findings, prefix=""):
    return "\n".join(f"- {prefix}{f['file']}:{f['line']} [{f['rule']}] {f['message']}" for f in findings)


def session_file_list(session):
    return STATE_DIR / session


def record_edited_file(session, root, relative):
    if session:
        head = git(root, "rev-parse", "HEAD").stdout.strip()
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with session_file_list(session).open("a", encoding="utf-8") as out:
            out.write(f"{root}\t{relative}\t{head}\n")


def edited_files_by_checkout(session):
    """{checkout: (files that still exist, the turn's base commit or None)}; the base is the HEAD at the first edit."""
    entries = session_file_list(session).read_text(encoding="utf-8").split("\n") if session_file_list(session).exists() else []
    files, bases = {}, {}
    for entry in filter(None, entries):
        root, relative, *head = entry.split("\t")
        root = Path(root)
        bases.setdefault(root, head[0] if head and head[0] else None)
        if (root / relative).exists():
            files.setdefault(root, set()).add(relative)
    return {root: (found, bases.get(root)) for root, found in files.items()}


REVIEW_PROMPT = Path(__file__).resolve().parent.parent / "turn-review.md"
REVIEW_MODEL = os.environ.get("TURN_REVIEW_MODEL", "haiku")
REVIEW_SECONDS = 120
MAX_REVIEW_DIFF = 150_000
FINDING_FIELDS = ("file", "line", "question", "finding")


class ReviewFailure(Exception):
    pass


def numbered(diff):
    """The diff with each added line prefixed by its line number in the new file, so findings can cite it."""
    out, line = [], 0
    for text in diff.split("\n"):
        header = re.match(r"^@@ -\S+ \+(\d+)", text)
        if header:
            line = int(header.group(1))
            out.append(text)
        elif text.startswith("+") and not text.startswith("+++"):
            out.append(f"+{line:5}| {text[1:]}")
            line += 1
        elif text.startswith(" "):
            out.append(f" {line:5}| {text[1:]}")
            line += 1
        else:
            out.append(text)
    return "\n".join(out)


def turn_diff(root, files, base="HEAD"):
    """What the working tree adds to these files since the turn's base commit (HEAD if unknown), committed or not;
    a file the base does not have shows whole."""
    base = base or "HEAD"
    parts = []
    for relative in files:
        if git(root, "cat-file", "-e", f"{base}:{relative}").returncode == 0:
            parts.append(git(root, "diff", base, "--", relative).stdout)
        else:
            parts.append(git(root, "diff", "--no-index", "--", "/dev/null", relative).stdout)
    return "".join(parts)


def findings_object(text):
    """The first JSON object in the reply that carries a findings list; prose around it is ignored."""
    decoder = json.JSONDecoder()
    for start in (m.start() for m in re.finditer(r"\{", text)):
        try:
            value, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and isinstance(value.get("findings"), list):
            return value["findings"]
    return None


def review(root, files, base=None):
    """The turn-end Claude review of the questions a diff alone cannot answer (layers L3–L5): a headless claude run
    with read-only tools on the checkout, from an empty directory so the project's own hooks do not run inside it.
    Only findings with every field and high confidence are kept: a wrong finding costs more than a missed one."""
    diff = turn_diff(root, files, base)
    if not diff.strip():
        return [], {}
    if len(diff) > MAX_REVIEW_DIFF:
        raise ReviewFailure(f"the turn's diff is {len(diff)} characters, over the {MAX_REVIEW_DIFF} the review reads")
    template = REVIEW_PROMPT.read_text(encoding="utf-8").replace("{root}", str(root))
    prompt = template.replace("{diff}", numbered(diff))
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as empty:
            out = subprocess.run(
                ["claude", "-p", "--model", REVIEW_MODEL, "--add-dir", str(root), "--allowedTools", "Read,Grep,Glob",
                 "--output-format", "json", "--max-turns", "30"],
                input=prompt, capture_output=True, text=True, cwd=empty, timeout=REVIEW_SECONDS,
            )
    except subprocess.TimeoutExpired:
        raise ReviewFailure(f"the review did not finish within {REVIEW_SECONDS} s")
    except FileNotFoundError:
        raise ReviewFailure("the claude command is not on PATH")
    try:
        envelope = json.loads(out.stdout)
    except json.JSONDecodeError:
        raise ReviewFailure(f"claude exited {out.returncode} with no JSON: {out.stderr.strip()[-300:]}")
    text = envelope.get("result") or ""
    findings = None if envelope.get("is_error") else findings_object(text)
    if findings is None:
        raise ReviewFailure(f"the review gave no findings object ({envelope.get('subtype')}): {text[:300]}")
    meta = {"seconds": round(time.monotonic() - started, 1), "cost_usd": envelope.get("total_cost_usd"),
            "turns": envelope.get("num_turns"), "diff_chars": len(diff), "model": REVIEW_MODEL,
            "dropped_low_confidence": sum(1 for f in findings if isinstance(f, dict) and f.get("confidence") != "high")}
    kept = [f for f in findings if isinstance(f, dict) and all(f.get(k) for k in FINDING_FIELDS) and f.get("confidence") == "high"]
    return kept, {**meta, "all_findings": findings}


def log_event(root, log_name, entry):
    """One JSON line in the main checkout's .abide/<log_name>.jsonl, beside abide's own events.jsonl, so the trial's
    catches can be counted per layer. A log that cannot be written is reported, never fatal to the hook."""
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    main = Path(common).parent if common else root
    stamped = {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "checkout": str(root), **entry}
    try:
        (main / ".abide").mkdir(exist_ok=True)
        with (main / ".abide" / f"{log_name}.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(stamped) + "\n")
    except OSError as failure:
        print(f"could not log to {main}/.abide/{log_name}.jsonl: {failure}", file=sys.stderr)


def log_review(root, session, files, findings, meta, error=None):
    log_event(root, "turn-review", {"session": session, "files": sorted(files), "findings": findings, **meta,
                                    **({"error": error} if error else {})})


def log_lint(root, session, hook, files, findings):
    """Every gate run of edit-lint and turn-check, findings or not: the clean runs are the denominator."""
    log_event(root, "lint", {"session": session, "hook": hook, "files": sorted(files),
                             "findings": [{k: f[k] for k in ("file", "line", "rule", "severity")} for f in findings]})
