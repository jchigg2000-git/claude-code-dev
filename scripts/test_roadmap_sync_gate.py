"""Regression tests: the roadmap sync gate fails only when first-party source moved and
ROADMAP.md did not, and its failure text points at a place that exists.

    python3 -m unittest scripts/test_roadmap_sync_gate.py
"""

import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "roadmap_sync_gate", Path(__file__).resolve().parent / "roadmap-sync-gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgsign=false", *args],
                   check=True, capture_output=True)


class RoadmapSyncGate(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        for rel in ("ROADMAP.md", "scripts/tool.py", "docs/notes.md", "skills/x/SKILL.md"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text("v1\n")
        git(self.root, "init", "-q")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "--no-verify", "-m", "init")
        self._cwd = os.getcwd()
        os.chdir(self.root)
        env = mock.patch.dict(os.environ)
        env.start()
        os.environ.pop(gate.SKIP_ENV, None)
        self.addCleanup(env.stop)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def touch(self, rel: str) -> None:
        (self.root / rel).write_text("v2\n")

    def test_clean_tree_passes(self):
        self.assertIsNone(gate.check())

    def test_source_change_without_roadmap_fails(self):
        self.touch("scripts/tool.py")
        problem = gate.check()
        self.assertIsNotNone(problem)
        self.assertIn("scripts/tool.py", problem)
        self.assertIn("delete", problem)
        self.assertNotIn("§0", problem)
        self.assertNotIn("RESUME", problem)

    def test_source_change_with_roadmap_passes(self):
        self.touch("scripts/tool.py")
        self.touch("ROADMAP.md")
        self.assertIsNone(gate.check())

    def test_docs_and_skills_changes_pass(self):
        self.touch("docs/notes.md")
        self.touch("skills/x/SKILL.md")
        self.assertIsNone(gate.check())

    def test_skip_env_passes(self):
        self.touch("scripts/tool.py")
        os.environ[gate.SKIP_ENV] = "1"
        self.assertIsNone(gate.check())


if __name__ == "__main__":
    unittest.main()
