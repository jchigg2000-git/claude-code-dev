"""Regression tests: githooks/pre-commit runs both commit gates, in order, and stops on the first
failure. Each case builds a throwaway repo with copies of the hook and both gate scripts, stages
a change, and runs `bash githooks/pre-commit` there. The real repo's index is never touched.

    python3 -m unittest scripts/test_pre_commit_hook.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKIP_ENV = "CCDEV_SKIP_ROADMAP_SYNC"


def clean_env(**extra):
    # A hook running this suite would leak GIT_INDEX_FILE and friends into the throwaway repo.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != SKIP_ENV}
    env.update(extra)
    return env


class PreCommitHook(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        shutil.copytree(REPO / "githooks", self.root / "githooks")
        (self.root / "scripts").mkdir()
        for name in ("provenance-gate.py", "roadmap-sync-gate.py"):
            shutil.copy2(REPO / "scripts" / name, self.root / "scripts" / name)
        (self.root / ".provenance").mkdir()
        (self.root / ".provenance" / "first-party.txt").write_text("commands/ok.md\n")
        (self.root / "commands").mkdir()
        (self.root / "commands" / "ok.md").write_text("# ok\n")
        shutil.copy2(REPO / "ROADMAP.md", self.root / "ROADMAP.md")
        self.git("init", "-q")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", "githooks")
        self.git("add", ".")
        self.git("commit", "-q", "--no-verify", "-m", "base")

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True,
                       capture_output=True, env=clean_env())

    def write_and_stage(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git("add", rel)

    def hook(self, **env):
        return subprocess.run(["bash", "githooks/pre-commit"], cwd=self.root,
                              capture_output=True, text=True, env=clean_env(**env))

    def test_clean_roadmap_edit_passes(self):
        with open(self.root / "ROADMAP.md", "a") as f:
            f.write("\nOne more line.\n")
        self.git("add", "ROADMAP.md")
        proc = self.hook()
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_unlisted_skill_is_blocked_by_provenance_gate(self):
        self.write_and_stage("skills/x/SKILL.md", "# x\n")
        proc = self.hook()
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("provenance gate — BLOCKED", proc.stderr)
        self.assertIn("skills/x/SKILL.md", proc.stderr)

    def test_scripts_change_without_roadmap_is_blocked_by_roadmap_gate(self):
        self.write_and_stage("scripts/new_tool.py", "print('hi')\n")
        proc = self.hook()
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("ROADMAP SYNC GATE: FAILED", proc.stderr)
        self.assertNotIn("provenance gate", proc.stderr)

    def test_roadmap_skip_env_lets_the_same_change_through(self):
        self.write_and_stage("scripts/new_tool.py", "print('hi')\n")
        proc = self.hook(**{SKIP_ENV: "1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
