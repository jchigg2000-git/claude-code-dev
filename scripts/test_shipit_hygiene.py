"""Regression tests for skills/shipit/hygiene-check.py (the mirror copy; the skill file itself is
never edited here). Each case builds a throwaway git repo and asserts: env_drift passes, fails
and appends missing keys under --fix-env; readme_commands catches a missing package.json
script, a missing Makefile target and a missing ./x.sh; changelog passes, warns and skips; and
main(--root) exits 1 on a failing repo and 0 on a clean one.

    python3 -m unittest scripts/test_shipit_hygiene.py
"""

import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "shipit_hygiene_check",
    Path(__file__).resolve().parent.parent / "skills" / "shipit" / "hygiene-check.py")
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t.invalid",
                    "-c", "commit.gpgsign=false", *args],
                   check=True, capture_output=True, text=True)


def make_repo(tmp, files):
    root = Path(tmp).resolve()
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "base")
    return root


APP = "import os\nkey = os.environ.get('API_KEY')\nport = os.getenv('PORT')\n"


class EnvDrift(unittest.TestCase):
    def test_pass_when_every_referenced_var_is_declared(self):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            root = make_repo(tmp, {"app.py": APP, ".env.example": "API_KEY=\n"})
            # PORT is platform noise and is never required.
            self.assertEqual(hc.check_env_drift(root, fix=False),
                             {"status": "pass", "env_file": ".env.example"})

    def test_fail_lists_missing_then_fix_env_appends_them(self):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            src = APP + "db = os.environ['DB_URL']\n"
            root = make_repo(tmp, {"app.py": src, ".env.example": "# keys\nAPI_KEY=x\n"})
            r = hc.check_env_drift(root, fix=False)
            self.assertEqual(r["status"], "fail")
            self.assertEqual(r["missing"], ["DB_URL"])
            self.assertIn("--fix-env", r["fix_command"])

            r = hc.check_env_drift(root, fix=True)
            self.assertEqual((r["status"], r["added"]), ("fixed", ["DB_URL"]))
            self.assertTrue((root / ".env.example").read_text().endswith("DB_URL=\n"))
            self.assertEqual(hc.check_env_drift(root, fix=False)["status"], "pass")

    def test_skip_without_example_and_test_files_ignored(self):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            root = make_repo(tmp, {"app.py": APP})
            self.assertEqual(hc.check_env_drift(root, fix=False)["status"], "skip")
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            root = make_repo(tmp, {"tests/conftest.py": "import os\nos.getenv('ONLY_IN_TESTS')\n",
                                   ".env.example": ""})
            self.assertEqual(hc.check_env_drift(root, fix=False)["status"], "pass")


PKG = json.dumps({"scripts": {"dev": "x", "lint": "x"}})


class ReadmeCommands(unittest.TestCase):
    def check(self, files):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            return hc.check_readme_commands(make_repo(tmp, files))

    def test_resolving_commands_pass(self):
        readme = "Run `npm run dev`, `npm lint`, `npm test`, `make build` and `./go.sh`.\n"
        r = self.check({"README.md": readme, "package.json": PKG,
                        "Makefile": "build:\n\techo\n", "go.sh": "#!/bin/sh\n"})
        self.assertEqual(r, {"status": "pass", "readme": "README.md"})

    def test_missing_package_script(self):
        r = self.check({"README.md": "`npm run deploy` and `pnpm seed`\n", "package.json": PKG})
        self.assertEqual(r["status"], "fail")
        self.assertEqual(len(r["broken"]), 2)
        self.assertIn("`npm run deploy` — script not in package.json", r["broken"])
        self.assertTrue(any(b.startswith("`pnpm seed`") for b in r["broken"]))

    def test_missing_makefile_target(self):
        r = self.check({"README.md": "`make deploy`\n", "Makefile": "build:\n\techo\n"})
        self.assertEqual(r["broken"], ["`make deploy` — target not in Makefile"])

    def test_missing_shell_script(self):
        r = self.check({"README.md": "`./setup.sh`\n"})
        self.assertEqual(r["broken"], ["`./setup.sh` — file does not exist"])

    def test_npm_command_containing_run_is_skipped(self):
        # Pins current behavior, not intent: the double-report guard skips any bare
        # `npm <cmd>` whose matched text contains the substring "run", so `npm build:run`
        # is never checked even though package.json has no such script. Fix it in
        # ~/.claude/skills/shipit, not in this mirror.
        r = self.check({"README.md": "`npm build:run`\n", "package.json": PKG})
        self.assertEqual(r["status"], "pass")

    def test_skip_without_readme(self):
        self.assertEqual(self.check({"package.json": PKG})["status"], "skip")


class Changelog(unittest.TestCase):
    def test_pass_when_changelog_modified(self):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            root = make_repo(tmp, {"CHANGELOG.md": "# Changes\n"})
            (root / "CHANGELOG.md").write_text("# Changes\n\n- new\n")
            self.assertEqual(hc.check_changelog(root),
                             {"status": "pass", "changelog": "CHANGELOG.md"})

    def test_warn_when_changelog_untouched(self):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            root = make_repo(tmp, {"CHANGELOG.md": "# Changes\n", "app.py": "x = 1\n"})
            (root / "app.py").write_text("x = 2\n")
            self.assertEqual(hc.check_changelog(root)["status"], "warn")

    def test_skip_without_changelog(self):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            root = make_repo(tmp, {"app.py": "x = 1\n"})
            self.assertEqual(hc.check_changelog(root),
                             {"status": "skip", "reason": "no CHANGELOG"})


class Main(unittest.TestCase):
    def run_main(self, root):
        out = io.StringIO()
        with mock.patch("sys.argv", ["hygiene-check.py", "--root", str(root)]), \
                redirect_stdout(out):
            return hc.main(), out.getvalue()

    def test_exit_1_on_fail_and_0_when_clean(self):
        with tempfile.TemporaryDirectory(prefix="hyg") as tmp:
            root = make_repo(tmp, {"app.py": APP, ".env.example": "", "README.md": "`./x.sh`\n"})
            rc, out = self.run_main(root)
            self.assertEqual(rc, 1)
            self.assertIn("[FAIL] env_drift", out)
            self.assertIn("[FAIL] readme_commands", out)

            (root / ".env.example").write_text("API_KEY=\n")
            (root / "x.sh").write_text("#!/bin/sh\n")
            rc, out = self.run_main(root)
            self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
