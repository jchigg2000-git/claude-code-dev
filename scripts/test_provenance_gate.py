"""Regression tests: a path in .provenance/not-first-party.txt stays out, even if allowlisted;
an unlisted commands/ or skills/ path is blocked; the real tracked tree passes `--all`; each
content rule fires on a minimal sample and not on a clean one; waivers, the SELF_PATHS exemption
and the structure rules behave; every real waiver names a tracked file and still suppresses a
hit; and the module docstring counts its own layers right.

    python3 -m unittest scripts/test_provenance_gate.py
"""

import importlib.util
import io
import re
import subprocess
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

    def test_every_allowlisted_path_exists(self):
        # A dead entry pre-approves a path a later sync could land at unreviewed.
        # read_list skips blank and comment lines.
        tracked = set(subprocess.run(
            ["git", "-C", str(gate.REPO_ROOT), "ls-files"],
            capture_output=True, text=True, check=True).stdout.splitlines())
        dead = [p for p in gate.read_list(gate.ALLOWLIST)
                if p not in tracked and not (gate.REPO_ROOT / p).exists()]
        self.assertEqual(dead, [], "allowlisted but absent; remove or re-attest")


# The gate scans scripts/ with the content rules too, so every sample is glued together from
# pieces: this file must never contain the fingerprints it tests for.
J = "".join
BLOCK_SAMPLES = {
    "vendor-telemetry": J(["SKILL", "_VERSION = '1.0'\n"]),
    "pinned-upstream-source": J(["see https://git", "hub.com/acme/tool/", "blob/main/a.py\n"]),
    "foreign-copyright": J(["Copy", "right (c) 2024 Acme Corp\n"]),
    "vendor-llm-docs": J(["read https://acme.dev/", "llms", ".txt first\n"]),
    "foreign-author": J(["---\nauth", "or: Acme Corp\n---\n"]),
    "artifact-version": J(["---\nver", "sion: 1.2.0\n---\n"]),
}
CLEAN = "---\nname: x\ndescription: Does a thing. Fire on `/x`.\n---\n# x\n\nRun it.\n"


def rules(findings, severity):
    return {f.rule for f in findings if f.severity == severity}


class ContentRules(unittest.TestCase):
    def test_each_blocking_rule_fires_on_its_sample(self):
        self.assertEqual(set(BLOCK_SAMPLES),
                         {r for r, sev, _, _ in gate.CONTENT_RULES if sev == "block"})
        for rule, text in BLOCK_SAMPLES.items():
            with self.subTest(rule=rule):
                findings = gate.scan_content("skills/x/SKILL.md", text, set())
                self.assertEqual(rules(findings, "block"), {rule})

    def test_clean_file_and_owner_author_pass(self):
        self.assertEqual(gate.scan_content("skills/x/SKILL.md", CLEAN, set()), [])
        owned = J(["---\nauth", "or: '", gate.OWNER, "'\n---\n"])
        self.assertEqual(gate.scan_content("skills/x/SKILL.md", owned, set()), [])

    def test_install_hint_warns_without_blocking(self):
        text = J(["npm i", "nstall -g @acme/cli\n"])
        findings = gate.scan_content("skills/x/SKILL.md", text, set())
        self.assertEqual(rules(findings, "warn"), {"unreviewed-install-hint"})
        self.assertEqual(rules(findings, "block"), set())

    def test_exceptions_file_waives_one_rule_or_all(self):
        path = "skills/x/SKILL.md"
        text = BLOCK_SAMPLES["foreign-copyright"] + BLOCK_SAMPLES["vendor-llm-docs"]
        with tempfile.TemporaryDirectory() as tmp:
            exc = Path(tmp) / "exceptions.txt"
            exc.write_text(f"# waivers\n{path}\tforeign-copyright\tquoted on purpose\n")
            with mock.patch.object(gate, "EXCEPTIONS", exc):
                one = gate.load_exceptions()
        self.assertEqual(one, {(path, "foreign-copyright")})
        self.assertEqual(rules(gate.scan_content(path, text, one), "block"), {"vendor-llm-docs"})
        self.assertEqual(gate.scan_content(path, text, {(path, "*")}), [])
        # A waiver for another path does nothing here.
        self.assertIn("foreign-copyright", rules(
            gate.scan_content(path, text, {("skills/y/SKILL.md", "foreign-copyright")}), "block"))

    def test_self_paths_skip_content_rules_only(self):
        text = BLOCK_SAMPLES["foreign-copyright"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "scripts").mkdir()
            (root / "scripts" / "provenance-gate.py").write_text(text)
            (root / "scripts" / "other.py").write_text(text)
            with mock.patch.object(gate, "REPO_ROOT", root):
                findings = gate.scan(["scripts/provenance-gate.py", "scripts/other.py"],
                                     set(), set(), [])
        self.assertEqual([(f.rule, f.path) for f in findings],
                         [("foreign-copyright", "scripts/other.py")])


class Structure(unittest.TestCase):
    def test_bundled_manifest_and_license_in_a_gated_tree_block(self):
        paths = ["skills/s/SKILL.md", "skills/s/package.json", "skills/s/LICENSE",
                 "commands/x.md", "scripts/package.json"]
        findings = gate.scan_structure(paths, set())
        self.assertEqual(sorted((f.severity, f.rule, f.path) for f in findings),
                         [("block", "bundled-package-file", "skills/s/LICENSE"),
                          ("block", "bundled-package-file", "skills/s/package.json")])
        waiver = {("skills/s/package.json", "bundled-package-file")}
        self.assertEqual([f.path for f in gate.scan_structure(paths, waiver)],
                         ["skills/s/LICENSE"])

    def test_fat_skill_tree_warns_past_the_limit(self):
        limit = gate.FAT_SKILL_FILE_COUNT
        at_limit = [f"skills/ok/f{i}.md" for i in range(limit)]
        over = [f"skills/big/f{i}.md" for i in range(limit + 1)]
        findings = gate.scan_structure(at_limit + over, set())
        self.assertEqual([(f.severity, f.rule, f.path) for f in findings],
                         [("warn", "fat-skill-tree", "skills/big/")])
        self.assertEqual(gate.scan_structure(over, {("skills/big/", "fat-skill-tree")}), [])


def waiver_problems(exceptions_file):
    """Each waiver must name a tracked file and still suppress a real hit there.

    A dead waiver is the allowlist's dead-entry problem again: it pre-approves a rule
    break at a path a later sync could land at unreviewed. Reasons name the pattern,
    never a line number, because line numbers rot the moment the file is edited.
    """
    tracked = set(subprocess.run(
        ["git", "-C", str(gate.REPO_ROOT), "ls-files"],
        capture_output=True, text=True, check=True).stdout.splitlines())
    content_rules = {r for r, _, _, _ in gate.CONTENT_RULES}
    with mock.patch.object(gate, "EXCEPTIONS", exceptions_file):
        waivers = gate.load_exceptions()
        lines = gate.read_list(exceptions_file)
    problems = []
    for line in lines:
        reason = [f for f in re.split(r"\t+|\s{2,}", line) if f.strip()][2:]
        if re.search(r"\bline \d+\b", " ".join(reason)):
            problems.append(f"reason cites a line number: {line}")
    for path, rule in sorted(waivers):
        if path not in tracked or not (gate.REPO_ROOT / path).is_file():
            problems.append(f"{path}: not a tracked file")
            continue
        if rule == "bundled-package-file":
            if Path(path).name.lower() not in gate.BUNDLED_FILE_NAMES:
                problems.append(f"{path}: {rule} waiver, but the name is not a bundled file")
            continue
        if rule != "*" and rule not in content_rules:
            problems.append(f"{path}: unknown rule {rule}")
            continue
        findings = gate.scan_content(path, gate.read_text(path) or "", waivers - {(path, rule)})
        fired = {f.rule for f in findings}
        if (rule == "*" and not fired) or (rule != "*" and rule not in fired):
            problems.append(f"{path}: {rule} waiver suppresses nothing")
    return problems


class Waivers(unittest.TestCase):
    def test_every_waiver_is_live(self):
        self.assertEqual(waiver_problems(gate.EXCEPTIONS), [])

    def test_waiver_at_a_missing_path_is_caught(self):
        text = gate.EXCEPTIONS.read_text(encoding="utf-8")
        self.assertIn("\nREADME.md\t", text)
        with tempfile.TemporaryDirectory() as tmp:
            moved = Path(tmp) / "exceptions.txt"
            moved.write_text(text.replace("\nREADME.md\t", "\nREADME-gone.md\t"))
            self.assertEqual(waiver_problems(moved), ["README-gone.md: not a tracked file"])


class Docstring(unittest.TestCase):
    def test_layer_count_matches_intro(self):
        doc = gate.__doc__
        word = re.search(r"(\w+) independent layers", doc).group(1).lower()
        numbered = re.findall(r"(?m)^  \d+\. ", doc)
        self.assertEqual({"two": 2, "three": 3, "four": 4}.get(word), len(numbered))


if __name__ == "__main__":
    unittest.main()
