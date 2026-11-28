"""Regression tests for mcp-servers/loose-ends/server.py: the summary counts unmerged
branches, and the parsers (memory repos tag, report sections, TODO scan) follow their rules.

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


class MemoryHits(LooseEndsBase):
    def write(self, name, text):
        (self.mem / f"{name}.md").write_text(text)

    def names(self):
        return {h["name"] for h in srv.memory_hits("widget")}

    def test_tag_excluding_repo_wins_over_body(self):
        self.write("other", "---\nrepos: [gadget]\n---\nwidget is mentioned here\n")
        self.assertNotIn("other", self.names())

    def test_empty_tag_is_global(self):
        self.write("global", "---\nrepos: []\n---\nwidget everywhere\n")
        self.assertNotIn("global", self.names())

    def test_untagged_whole_word_only(self):
        self.write("whole", "Fix the widget build.\n")
        self.write("substr", "All the widgets are fine.\n")
        self.write("MEMORY", "widget index line\n")
        self.assertEqual(self.names(), {"whole"})


class Reports(LooseEndsBase):
    def test_report_line_and_indented_follow_up(self):
        srv.HYGIENE_REPORT.write_text(
            "# Report\n\n## Broken links (2)\n\n- **gadget** bad link\n"
            "## Stale docs (1)\n\n- **widget** README is stale\n  run: /update-docs\n"
            "- **other** thing\n")
        sections = srv._parse_report_for_repo(srv.HYGIENE_REPORT, "widget")
        self.assertEqual(sections, {
            "Stale docs (1)": ["- **widget** README is stale", "run: /update-docs"]})

    def test_sysdoc_stale_section(self):
        srv.SYSDOC_REPORT.write_text("## Stale (1)\n\n- **widget** 40 commits behind\n")
        self.assertEqual(srv.sysdoc_status("widget")["status"], "stale")


class TodoMarkers(LooseEndsBase):
    def test_branch_diff_source_only(self):
        repo = self.make_repo()
        git(repo, "checkout", "-q", "-b", "feature")
        (repo / "new.py").write_text("x = 1\n# TODO: x\n")
        (repo / "notes.md").write_text("TODO: write docs\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "--no-verify", "-m", "work")

        todos = srv.todo_markers(repo)
        self.assertEqual(todos["count"], 1)
        self.assertEqual(todos["sample"][0]["file"], "new.py")
        self.assertEqual(todos["sample"][0]["text"], "x")


if __name__ == "__main__":
    unittest.main()
