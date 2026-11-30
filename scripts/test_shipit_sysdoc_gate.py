"""Regression tests for skills/shipit/sysdoc-gate.py (the mirror copy; the skill file itself is
never edited here). evaluate() is pure and decides R6 (at least 2 new non-test, non-shadcn
source files) and R7 (a new file under a migrations dir, or any change to schema.sql or
schema.prisma). main(--root, --range) is checked on a throwaway git repo: exit 1 when the gate
fires, 0 when it does not.

    python3 -m unittest scripts/test_shipit_sysdoc_gate.py
"""

import importlib.util
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "shipit_sysdoc_gate",
    Path(__file__).resolve().parent.parent / "skills" / "shipit" / "sysdoc-gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def r6_fires(added):
    files, _ = gate.evaluate(set(added), set(added))
    return len(files) >= 2


def r7_paths(added=(), changed=()):
    _, hits = gate.evaluate(set(added), set(added) | set(changed))
    return [h["path"] for h in hits]


class R6(unittest.TestCase):
    def test_fires_at_two_source_files_not_one(self):
        self.assertFalse(r6_fires(["src/a.ts"]))
        self.assertTrue(r6_fires(["src/a.ts", "lib/b.py"]))

    def test_test_paths_excluded(self):
        for p in ("src/a.test.ts", "src/a.spec.js", "pkg/a_test.go", "app/tests/x.py",
                  "app/__tests__/x.js", "app/spec/x.rb"):
            with self.subTest(path=p):
                self.assertFalse(gate.is_structural_source(p))
        self.assertFalse(r6_fires(["src/a.ts", "src/a.test.ts"]))

    def test_shadcn_ui_excluded(self):
        self.assertFalse(gate.is_structural_source("src/components/ui/button.tsx"))
        self.assertFalse(r6_fires(["src/a.ts", "src/components/ui/card.tsx"]))

    def test_root_level_test_and_ui_dirs_are_not_excluded(self):
        # Pins current behavior: the markers need a leading "/", and git paths are relative,
        # so a top-level tests/ or components/ui/ counts as source. Fix it in
        # ~/.claude/skills/shipit, not in this mirror.
        self.assertTrue(gate.is_structural_source("tests/x.py"))
        self.assertTrue(gate.is_structural_source("components/ui/button.tsx"))

    def test_non_source_extensions_excluded(self):
        for p in ("README.md", "data.json", "style.css", "q.sql", "Dockerfile"):
            with self.subTest(path=p):
                self.assertFalse(gate.is_structural_source(p))
        self.assertFalse(r6_fires(["src/a.ts", "docs/b.md", "c.yaml"]))


class R7(unittest.TestCase):
    def test_new_file_under_each_migrations_dir(self):
        for p in ("migrations/0001_init.sql", "prisma/migrations/2026_x/migration.sql",
                  "db/migrate/20260101_add.rb"):
            with self.subTest(path=p):
                self.assertEqual(r7_paths(added=[p]), [p])

    def test_changed_but_not_new_migration_does_not_fire(self):
        self.assertEqual(r7_paths(changed=["migrations/0001_init.sql"]), [])

    def test_schema_change_fires(self):
        self.assertEqual(r7_paths(changed=["prisma/schema.prisma"]), ["prisma/schema.prisma"])
        self.assertEqual(r7_paths(changed=["db/schema.sql"]), ["db/schema.sql"])
        self.assertEqual(r7_paths(changed=["db/seed.sql"]), [])


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t.invalid",
                    "-c", "commit.gpgsign=false", *args],
                   check=True, capture_output=True, text=True)


def commit(root, files, msg):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", msg)


class Main(unittest.TestCase):
    def run_main(self, root):
        out = io.StringIO()
        argv = ["sysdoc-gate.py", "--root", str(root), "--range", "base..HEAD"]
        with mock.patch("sys.argv", argv), redirect_stdout(out):
            return gate.main(), out.getvalue()

    def test_exit_0_on_one_new_file_then_1_on_two(self):
        with tempfile.TemporaryDirectory(prefix="sdg") as tmp:
            root = Path(tmp).resolve()
            git(root, "init", "-q")
            commit(root, {"README.md": "x\n"}, "base")
            git(root, "tag", "base")

            commit(root, {"src/a.py": "a = 1\n"}, "one")
            rc, out = self.run_main(root)
            self.assertEqual(rc, 0, out)
            self.assertIn("skip (1 new source(s)", out)

            commit(root, {"src/b.py": "b = 1\n"}, "two")
            rc, out = self.run_main(root)
            self.assertEqual(rc, 1, out)
            self.assertIn("R6: 2 new source file(s)", out)

    def test_exit_1_on_schema_change(self):
        with tempfile.TemporaryDirectory(prefix="sdg") as tmp:
            root = Path(tmp).resolve()
            git(root, "init", "-q")
            commit(root, {"prisma/schema.prisma": "model A {}\n"}, "base")
            git(root, "tag", "base")
            commit(root, {"prisma/schema.prisma": "model A { id Int }\n"}, "edit")
            rc, out = self.run_main(root)
            self.assertEqual(rc, 1, out)
            self.assertIn("R7:", out)


if __name__ == "__main__":
    unittest.main()
