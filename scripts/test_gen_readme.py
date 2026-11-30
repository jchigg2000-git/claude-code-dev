"""Regression tests: the README catalog uses plain summaries, not the descriptions Claude reads;
frontmatter block scalars fold to one line; the first-sentence fallback cuts trigger text and
caps length; table cells are escaped; and missing markers or an unknown group are errors.

    python3 -m unittest scripts/test_gen_readme.py
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "gen_readme", Path(__file__).resolve().parent / "gen-readme.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

README = "# t\n\n<!-- BEGIN:catalog -->\n<!-- END:catalog -->\n\n## License\n"


def make_repo(root: Path, entries: dict) -> None:
    (root / "docs").mkdir()
    (root / "commands").mkdir()
    (root / "skills" / "new-skill").mkdir(parents=True)
    (root / "commands" / "shipit.md").write_text(
        "---\ndescription: Ship the tree. Fire on `/shipit`.\n---\nbody\n")
    (root / "skills" / "new-skill" / "SKILL.md").write_text(
        "---\nname: new-skill\ndescription: Does a new thing for you. More detail. Fire on `/new-skill`.\n---\n")
    catalog = {"groups": [{"id": "ship", "title": "Ship and save work", "blurb": "b"}],
               "entries": entries}
    (root / gen.CATALOG).write_text(json.dumps(catalog))


class Catalog(unittest.TestCase):
    def test_summary_wins_and_uncatalogued_entry_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, {"commands/shipit": {"group": "ship", "summary": "Commits and pushes."}})
            out, missing = gen.render(README, root)

        self.assertIn("| [`/shipit`](commands/shipit.md) | command | Commits and pushes. |", out)
        self.assertNotIn("Ship the tree", out)
        self.assertEqual(missing, ["skills/new-skill"])
        unsorted = out.split("### Not yet summarized", 1)[1]
        self.assertIn("| skill | Does a new thing for you. |", unsorted)
        self.assertNotIn("Fire on", out)
        self.assertIn("## License", out)  # text outside the markers survives

    def test_catalog_key_without_a_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, {"commands/gone": {"group": "ship", "summary": "Was removed."}})
            with self.assertRaises(SystemExit) as ctx:
                gen.render(README, root)
        self.assertIn("commands/gone", str(ctx.exception))

    def test_real_repo_catalog_summarizes_every_entry(self):
        readme = (gen.REPO_ROOT / "README.md").read_text(encoding="utf-8")
        out, missing = gen.render(readme, gen.REPO_ROOT)
        self.assertEqual(missing, [])
        self.assertNotIn("Not yet summarized", out)


class Frontmatter(unittest.TestCase):
    def test_block_scalars_fold_and_stop_at_the_next_key(self):
        text = ("---\nname: x\ndescription: >\n  Line one\n\n  line two.\nnote: |-\n"
                "  keep\n    this\nlast: 'quoted'\ntitle: \"dq\"\n---\nbody line\n")
        fm, body = gen.parse_frontmatter(text)
        self.assertEqual(fm, {"name": "x", "description": "Line one line two.",
                              "note": "keep this", "last": "quoted", "title": "dq"})
        self.assertEqual(body, "body line")

    def test_no_frontmatter_returns_text_unchanged(self):
        text = "# Title\n\nname: not frontmatter\n"
        self.assertEqual(gen.parse_frontmatter(text), ({}, text))


class Fallback(unittest.TestCase):
    def test_first_sentence_drops_trigger_text_and_caps_length(self):
        self.assertEqual(gen.first_sentence("Ships the tree. More detail. Fire on `/shipit`."),
                         "Ships the tree.")
        self.assertEqual(gen.first_sentence("Ships the tree Fire on `/shipit`. Then more."),
                         "Ships the tree")
        long = gen.first_sentence("word " * 60)
        self.assertEqual(len(long), 200)
        self.assertTrue(long.endswith("…"))

    def test_cell_escapes_pipes_and_newlines(self):
        self.assertEqual(gen.cell(" a | b\nc "), "a \\| b c")


class Markers(unittest.TestCase):
    def test_missing_markers_exit(self):
        with self.assertRaises(SystemExit) as ctx:
            gen.replace_between("# no markers\n", "catalog", "x")
        self.assertIn("BEGIN:catalog", str(ctx.exception))

    def test_text_outside_markers_is_byte_identical(self):
        head = "# T\r\n  trailing  \n\n<!-- BEGIN:catalog -->"
        tail = "<!-- END:catalog -->\n\n## License\t\n\n"
        out = gen.replace_between(head + "\nold row\n" + tail, "catalog", "NEW")
        self.assertEqual(out, head + "\nNEW\n" + tail)

    def test_unknown_group_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, {"commands/shipit": {"group": "nope", "summary": "Commits."}})
            with self.assertRaises(SystemExit) as ctx:
                gen.render(README, root)
        self.assertIn("unknown group", str(ctx.exception))
        self.assertIn("commands/shipit", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
