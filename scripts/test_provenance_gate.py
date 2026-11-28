"""Regression tests: a path in .provenance/not-first-party.txt stays out, even if allowlisted;
an unlisted commands/ or skills/ path is blocked; and the real tracked tree passes `--all`.

    python3 -m unittest scripts/test_provenance_gate.py
"""

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "provenance_gate", Path(__file__).resolve().parent / "provenance-gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class KnownThirdParty(unittest.TestCase):
    def test_listed_path_is_blocked_and_cannot_be_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prov = root / ".provenance"
            prov.mkdir()
            (root / "skills" / "vendor-thing").mkdir(parents=True)
            (root / "skills" / "vendor-thing" / "SKILL.md").write_text("# vendor\n")
            deny = prov / "not-first-party.txt"
            deny.write_text("skills/vendor-thing/\tsomeone else's bundle\n")
            allow = prov / "first-party.txt"
            allow.write_text("skills/vendor-thing/SKILL.md\n")

            with mock.patch.multiple(gate, REPO_ROOT=root, PROV_DIR=prov,
                                     ALLOWLIST=allow, NOT_FIRST_PARTY=deny):
                # Allowlisted by mistake: the deny list still wins.
                findings = gate.scan(["skills/vendor-thing/SKILL.md"], gate.load_allowlist(),
                                     set(), gate.load_denylist())
                self.assertIn("known-third-party",
                              [f.rule for f in findings if f.severity == "block"])

                # And it cannot be attested back in.
                allow.write_text("")
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(gate.attest(["skills/vendor-thing"]), 2)
                self.assertNotIn("vendor-thing", allow.read_text())


class Allowlist(unittest.TestCase):
    def test_unlisted_skill_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prov = root / ".provenance"
            prov.mkdir()
            (root / "skills" / "x").mkdir(parents=True)
            (root / "skills" / "x" / "SKILL.md").write_text("# x\n")
            allow = prov / "first-party.txt"
            allow.write_text("skills/other/SKILL.md\n")

            with mock.patch.multiple(gate, REPO_ROOT=root, PROV_DIR=prov, ALLOWLIST=allow,
                                     EXCEPTIONS=prov / "exceptions.txt",
                                     NOT_FIRST_PARTY=prov / "not-first-party.txt"):
                findings = gate.scan(["skills/x/SKILL.md"], gate.load_allowlist(),
                                     gate.load_exceptions(), gate.load_denylist())
        self.assertEqual([(f.rule, f.path) for f in findings if f.severity == "block"],
                         [("unlisted-path", "skills/x/SKILL.md")])

    def test_real_tracked_tree_passes_all(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["provenance-gate.py", "--all", "--quiet"]), \
                redirect_stdout(out), redirect_stderr(err):
            rc = gate.main()
        self.assertEqual(rc, 0, err.getvalue())
        self.assertNotIn("BLOCKED", err.getvalue())


if __name__ == "__main__":
    unittest.main()
