"""Tests for edit-lint, turn-check and lintlib, with a stand-in `claude` on PATH so no model is called.

    python3 -m unittest .claude/skills/compliance-gate/bin/test_lint_hooks.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parent
sys.path.insert(0, str(BIN))
import lintlib  # noqa: E402

FAKE_CLAUDE = """#!/bin/sh
cat > /dev/null
printf '%s' "$FAKE_CLAUDE_REPLY"
"""


def run(cmd, cwd, stdin=None, env=None):
    return subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, env=env)


class Repo:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True)
        run(["git", "init", "-q"], root)
        (root / ".abide").mkdir()
        (root / ".abide" / "rubric.json").write_text("{}")
        self.write("server/src/main/scala/x/Old.scala", "package x\n\nobject Old:\n  val n = 1\n")
        run(["git", "add", "-A"], root)
        run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"], root)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path


class LintlibTest(unittest.TestCase):
    def test_numbered_prefixes_added_and_context_lines(self):
        diff = "@@ -1,2 +10,3 @@\n context\n+added\n+again\n-gone"
        self.assertEqual(lintlib.numbered(diff).split("\n")[1:4], ["    10| context", "+   11| added", "+   12| again"])

    def test_findings_object_skips_prose_and_unrelated_braces(self):
        text = 'I checked {the siblings}. {"findings": [{"file": "a"}]} and } done'
        self.assertEqual(lintlib.findings_object(text), [{"file": "a"}])
        self.assertIsNone(lintlib.findings_object("nothing here"))


class HookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.repo = Repo(base / "repo")
        fake = base / "fakebin"
        fake.mkdir()
        (fake / "claude").write_text(FAKE_CLAUDE)
        (fake / "claude").chmod(0o755)
        self.env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "XDG_STATE_HOME": str(base / "state")}

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, name, payload, reply=None):
        env = {**self.env, "FAKE_CLAUDE_REPLY": json.dumps(reply or {"result": '{"findings": []}', "is_error": False})}
        return run([str(BIN / name)], self.repo.root, json.dumps(payload), env)

    def edit(self, relative, text):
        path = self.repo.write(relative, text)
        return self.hook("edit-lint", {"session_id": "s", "cwd": str(self.repo.root), "tool_name": "Write",
                                       "tool_input": {"file_path": str(path)}})

    def test_edit_lint_reports_an_added_violation_only(self):
        out = self.edit("server/src/main/scala/x/Old.scala",
                        "package x\n\nobject Old:\n  val n = 1\n  def due(at: java.time.Instant, d: scala.concurrent.duration.FiniteDuration) = at.plus(d.toJava)\n")
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("duration-to-java-at-call-site", out.stderr)

    def test_turn_check_blocks_once_on_a_high_confidence_finding_then_clears(self):
        self.edit("server/src/main/scala/x/Old.scala", "package x\n\nobject Old:\n  val n = 2\n")
        finding = {"file": "server/src/main/scala/x/Old.scala", "line": 4, "question": "scala-plain-readable-names",
                   "finding": "n says nothing", "evidence": "Old.scala:4", "fix": "rename", "confidence": "high"}
        reply = {"result": json.dumps({"findings": [finding, {**finding, "confidence": "medium"}]}), "is_error": False}
        first = self.hook("turn-check", {"session_id": "s", "cwd": str(self.repo.root)}, reply)
        decision = json.loads(first.stdout)
        self.assertEqual(decision["decision"], "block")
        self.assertEqual(decision["reason"].count("[scala-plain-readable-names]"), 1)
        second = self.hook("turn-check", {"session_id": "s", "cwd": str(self.repo.root), "stop_hook_active": True}, reply)
        self.assertEqual(second.stdout, "")
        self.assertFalse((Path(self.env["XDG_STATE_HOME"]) / "compliance-gate" / "edited-files" / "s").exists())
        logged = [json.loads(line) for line in (self.repo.root / ".abide" / "turn-review.jsonl").read_text().splitlines()]
        self.assertEqual(len(logged), 1)

    def test_turn_check_reviews_changes_the_turn_already_committed(self):
        self.edit("server/src/main/scala/x/Old.scala", "package x\n\nobject Old:\n  val n = 4\n")
        run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "mid-turn"], self.repo.root)
        self.hook("turn-check", {"session_id": "s", "cwd": str(self.repo.root)})
        logged = json.loads((self.repo.root / ".abide" / "turn-review.jsonl").read_text().splitlines()[-1])
        self.assertGreater(logged["diff_chars"], 0)
        lint = [json.loads(line) for line in (self.repo.root / ".abide" / "lint.jsonl").read_text().splitlines()]
        self.assertEqual([entry["hook"] for entry in lint], ["edit-lint", "turn-check"])
        self.assertTrue(all(entry["seconds"] >= 0 for entry in lint))

    def test_turn_check_lints_a_violation_the_turn_already_committed(self):
        self.edit("server/src/main/scala/x/Old.scala",
                  "package x\n\nobject Old:\n  val n = 1\n  def due(at: java.time.Instant, d: scala.concurrent.duration.FiniteDuration) = at.plus(d.toJava)\n")
        run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "mid-turn"], self.repo.root)
        out = self.hook("turn-check", {"session_id": "s", "cwd": str(self.repo.root)})
        self.assertIn("duration-to-java-at-call-site", json.loads(out.stdout)["reason"])

    def test_turn_base_is_the_first_recorded_head_the_branch_still_descends_from(self):
        root = self.repo.root
        first = run(["git", "rev-parse", "HEAD"], root).stdout.strip()
        self.repo.write("server/src/main/scala/x/Old.scala", "package x\n\nobject Old:\n  val n = 5\n")
        run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "mid-turn"], root)
        second = run(["git", "rev-parse", "HEAD"], root).stdout.strip()
        self.assertEqual(lintlib.turn_base(root, ["", first, second]), first)
        run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--amend", "-m", "rewritten"], root)
        self.assertEqual(lintlib.turn_base(root, [second]), "HEAD")
        self.assertEqual(lintlib.turn_base(root, []), "HEAD")

    def test_turn_check_reports_a_failed_review_without_blocking(self):
        self.edit("server/src/main/scala/x/Old.scala", "package x\n\nobject Old:\n  val n = 3\n")
        out = self.hook("turn-check", {"session_id": "s", "cwd": str(self.repo.root)}, {"result": "no json", "is_error": False})
        self.assertEqual(out.stdout, "")
        self.assertIn("review", out.stderr)


if __name__ == "__main__":
    unittest.main()
