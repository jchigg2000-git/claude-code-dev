"""Regression tests for mcp-servers/loose-ends/server.py: the summary counts unmerged
branches.

    python3 -m unittest scripts/test_loose_ends_server.py

Every data source is pointed at a tempdir, so nothing reads ~/.claude or ~/Projects.
"""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "loose_ends_server",
    Path(__file__).resolve().parent.parent / "mcp-servers" / "loose-ends" / "server.py")
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
                   check=True, capture_output=True)


class LooseEndsBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.addCleanup(self._tmp.cleanup)
        self.mem = self.tmp / "memory"
        self.mem.mkdir()
        for name, value in (("MEMORY_DIR", self.mem),
                            ("PROJECTS_ROOT", self.tmp),
                            ("HYGIENE_REPORT", self.tmp / "hygiene.md"),
                            ("SYSDOC_REPORT", self.tmp / "sysdoc.md")):
            p = mock.patch.object(srv, name, value)
            p.start()
            self.addCleanup(p.stop)

    def make_repo(self, name="widget") -> Path:
        repo = self.tmp / name
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / "app.py").write_text("print(1)\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "--no-verify", "-m", "init")
        git(repo, "update-ref", "refs/remotes/origin/main", "main")
        return repo


class Summary(LooseEndsBase):
    def test_unmerged_branch_is_counted(self):
        repo = self.make_repo()
        git(repo, "checkout", "-q", "-b", "feature")
        (repo / "extra.txt").write_text("more\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "--no-verify", "-m", "extra")
        git(repo, "checkout", "-q", "main")

        result = srv.get_loose_ends(str(repo))
        self.assertEqual(result["git"]["unmerged_branches"]["count"], 1)
        self.assertTrue(result["summary"].startswith("1 loose end"), result["summary"])

    def test_description_names_only_real_checks(self):
        desc = srv.TOOLS[0]["description"]
        for gone in ("env drift", "README commands", "unpushed"):
            self.assertNotIn(gone, desc)
        self.assertIn("unmerged branches", desc)


if __name__ == "__main__":
    unittest.main()
