"""What edit-lint and turn-lint share: where an edit landed, which lines it added, and the gate run on those files.

The list of files a session edited lives outside every repository, in one file per session, because a session can
edit several repositories (the spine and a project under it) and their worktrees. Each line is `<checkout>\t<path>`.
"""
import json
import os
import re
import subprocess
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
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with session_file_list(session).open("a", encoding="utf-8") as out:
            out.write(f"{root}\t{relative}\n")


def edited_files_by_checkout(session):
    entries = session_file_list(session).read_text(encoding="utf-8").split("\n") if session_file_list(session).exists() else []
    by_checkout = {}
    for entry in filter(None, entries):
        root, relative = entry.split("\t", 1)
        if (Path(root) / relative).exists():
            by_checkout.setdefault(Path(root), set()).add(relative)
    return by_checkout
