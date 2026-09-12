import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from scripts.merge_dark_theme import (
    ROOT,
    THEME_FILES,
    build_theme,
    merge_theme,
    parse_jsonc,
    read_theme,
)


class JsoncTests(unittest.TestCase):
    def test_comments_and_trailing_commas(self):
        self.assertEqual(
            parse_jsonc('/* start */ {"a": [1, // item\n 2,], "b": true, /* end */}'),
            {"a": [1, 2], "b": True},
        )

    def test_strings_are_unchanged(self):
        expected = {
            "url": "vscode://schemas/color-theme",
            "escapes": 'quote: " backslash: \\ /* string */ // string ,} ,]',
            "unicode": "暗色主题",
        }
        self.assertEqual(parse_jsonc(json.dumps(expected, ensure_ascii=False)), expected)

    def test_invalid_inputs_are_rejected(self):
        for value in (
            '{"a": 1', '{"a": "unterminated}', '{"a": 1 /* unterminated',
            '{"a":,}', '[,]', '[1,,]', '{"a": NaN}', '{"a": Infinity}',
            '{"a": "line\nbreak"}', '{"a": 1 /* comment */ 2}',
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_jsonc(value)

    def test_errors_keep_line_numbers(self):
        with self.assertRaises(json.JSONDecodeError) as error:
            parse_jsonc('/* first\nsecond */\n{"a": }')
        self.assertEqual(error.exception.lineno, 3)

    def test_file_errors_identify_source(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.json"
            for content in ('[]', '{', '{"tokenColors": "external.json"}'):
                path.write_text(content, encoding="utf-8")
                with self.subTest(content=content), self.assertRaisesRegex(ValueError, "broken.json"):
                    read_theme(path)
            with self.assertRaisesRegex(ValueError, "missing.json"):
                read_theme(Path(directory) / "missing.json")


class MergeTests(unittest.TestCase):
    def test_recursive_defaults_and_existing_values(self):
        source = {
            "colors": {"parent": "#111111", "shared": "#222222"},
            "nested": {"one": {"a": 1, "b": 2}},
            "enabled": True, "empty": "parent", "null": 1,
            "array": [1], "empty_array": [1], "different_type": {"a": 1},
        }
        target = {
            "colors": {"shared": "#333333"}, "nested": {"one": {"b": 3}},
            "enabled": False, "empty": "", "null": None,
            "array": [2], "empty_array": [], "different_type": "child",
        }
        originals = copy.deepcopy((source, target))
        result = merge_theme(source, target)
        self.assertEqual(result["colors"], {"parent": "#111111", "shared": "#333333"})
        self.assertEqual(result["nested"], {"one": {"a": 1, "b": 3}})
        for key in ("enabled", "empty", "null", "array", "empty_array", "different_type"):
            self.assertEqual(result[key], target[key])
        self.assertEqual((source, target), originals)
        result["nested"]["one"]["a"] = 99
        self.assertEqual(source["nested"]["one"]["a"], 1)

    def test_token_rules_preserve_duplicates_order_and_metadata(self):
        parent = {"name": "Parent rule", "scope": ["comment", "string"],
                  "settings": {"foreground": "#111111", "fontStyle": "italic"}}
        child = {"scope": "comment", "settings": {"foreground": "#222222"}}
        source = {"$schema": "parent-schema", "name": "Parent", "include": "parent.json",
                  "tokenColors": [parent, child]}
        target = {"$schema": "child-schema", "name": "Child", "include": "child.json",
                  "tokenColors": [child]}
        result = merge_theme(source, target)
        self.assertEqual(result["tokenColors"], [parent, child, child])
        self.assertEqual(result["$schema"], "child-schema")
        self.assertEqual(result["name"], "Child")
        self.assertNotIn("include", result)
        inherited = merge_theme(source, {})
        self.assertNotIn("name", inherited)
        self.assertNotIn("$schema", inherited)
        self.assertEqual(inherited["tokenColors"], [parent, child])

    def test_semantic_settings_and_unknown_fields_are_inherited(self):
        source = {"semanticTokenColors": {"newOperator": "#111111", "x": {"bold": True}},
                  "semanticHighlighting": True, "futureField": {"x": 1}}
        target = {"semanticTokenColors": {"newOperator": "#222222", "x": {"italic": True}}}
        result = merge_theme(source, target)
        self.assertEqual(result["semanticTokenColors"],
                         {"newOperator": "#222222", "x": {"bold": True, "italic": True}})
        self.assertTrue(result["semanticHighlighting"])
        self.assertEqual(result["futureField"], {"x": 1})

    def test_repository_chain(self):
        before = {name: (ROOT / "themes" / name).read_bytes() for name in THEME_FILES}
        themes = [read_theme(ROOT / "themes" / name) for name in THEME_FILES]
        result = build_theme()
        expected_colors, expected_semantic, expected_rules = {}, {}, []
        for theme in themes:
            expected_colors.update(theme.get("colors", {}))
            expected_semantic.update(theme.get("semanticTokenColors", {}))
            expected_rules.extend(theme.get("tokenColors", []))
        self.assertEqual(result["colors"], expected_colors)
        self.assertEqual(result["semanticTokenColors"], expected_semantic)
        self.assertEqual(result["tokenColors"], expected_rules)
        self.assertEqual(result["name"], themes[-1]["name"])
        self.assertEqual(result["$schema"], themes[-1]["$schema"])
        self.assertEqual(result["type"], themes[-1]["type"])
        self.assertNotIn("include", result)
        self.assertEqual(before, {name: (ROOT / "themes" / name).read_bytes() for name in THEME_FILES})

    def test_cli_is_repeatable_and_independent_of_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            copy_inputs(root)
            before = {name: (root / "themes" / name).read_bytes() for name in THEME_FILES}
            command = [sys.executable, str(root / "scripts" / "merge_dark_theme.py")]
            subprocess.run(command, cwd=directory, check=True, capture_output=True)
            first = (root / "2026-dark.json").read_bytes()
            subprocess.run(command, cwd=root / "themes", check=True, capture_output=True)
            self.assertEqual(first, (root / "2026-dark.json").read_bytes())
            self.assertEqual(json.loads(first), build_theme())
            self.assertTrue(first.endswith(b"\n"))
            self.assertIn(b'\n\t"', first)
            self.assertEqual(before, {name: (root / "themes" / name).read_bytes() for name in THEME_FILES})


def copy_inputs(root):
    (root / "scripts").mkdir(parents=True)
    (root / "themes").mkdir()
    shutil.copy2(ROOT / "scripts" / "merge_dark_theme.py", root / "scripts")
    for name in THEME_FILES:
        shutil.copy2(ROOT / "themes" / name, root / "themes")


@unittest.skipUnless(all(shutil.which(tool) for tool in ("git", "bash", "rsync", "jq", "python3")),
                     "Workflow integration requires git, bash, rsync, jq and python3")
class WorkflowTests(unittest.TestCase):
    """Run the actual sync shell block with a temporary checkout and local remote."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.root = self.base / "checkout"
        copy_inputs(self.root)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        DEFAULT_BRANCH="main", GITHUB_OUTPUT=str(self.base / "outputs"))
        self.run_command("git", "init", "-b", "main")
        self.run_command("git", "config", "user.name", "Test")
        self.run_command("git", "config", "user.email", "test@example.invalid")
        self.run_command(sys.executable, "scripts/merge_dark_theme.py")
        self.run_command("git", "add", "themes", "scripts", "2026-dark.json")
        self.run_command("git", "commit", "-m", "Initial")
        remote = self.base / "remote.git"
        self.run_command("git", "init", "--bare", str(remote))
        self.run_command("git", "remote", "add", "origin", str(remote))
        self.run_command("git", "push", "origin", "main")
        self.upstream = self.root / ".upstream"
        source = self.upstream / "extensions" / "theme-defaults" / "themes"
        shutil.copytree(self.root / "themes", source)
        self.run_command("git", "init", str(self.upstream))
        self.run_command("git", "-C", str(self.upstream), "-c", "user.name=Test",
                         "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "Upstream")
        workflow = (ROOT / ".github" / "workflows" / "sync.yml").read_text()
        block = workflow.split("      - name: Mirror and push themes\n", 1)[1]
        self.shell = textwrap.dedent(block.split("        run: |\n", 1)[1].split("\n  notify:", 1)[0])

    def run_command(self, *command):
        return subprocess.run(command, cwd=self.root, env=self.env,
                              text=True, capture_output=True, check=True).stdout.strip()

    def run_sync(self):
        return subprocess.run(["bash", "-c", self.shell], cwd=self.root, env=self.env,
                              text=True, capture_output=True)

    def test_unchanged_run_does_not_commit(self):
        before = self.run_command("git", "rev-parse", "HEAD")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, self.run_command("git", "rev-parse", "HEAD"))
        self.assertIn("changed=false", (self.base / "outputs").read_text())

    def test_only_generated_file_changed_is_committed_and_listed(self):
        (self.root / "2026-dark.json").write_text("{}\n")
        self.run_command("git", "add", "2026-dark.json")
        self.run_command("git", "commit", "-m", "Stale generated theme")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.run_command("git", "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"),
                         "2026-dark.json")
        outputs = dict(line.split("=", 1) for line in (self.base / "outputs").read_text().splitlines())
        self.assertEqual(outputs["changed"], "true")
        self.assertEqual(json.loads(outputs["files_json"]), "M\t2026-dark.json\n")
        self.assertEqual(outputs["commit_sha"], self.run_command("git", "rev-parse", "origin/main"))
        self.assertEqual(json.loads((self.root / "2026-dark.json").read_text()), build_theme())

    def test_invalid_upstream_blocks_commit(self):
        before = self.run_command("git", "rev-parse", "HEAD")
        output_before = (self.root / "2026-dark.json").read_bytes()
        (self.upstream / "extensions/theme-defaults/themes/dark_vs.json").write_text("{broken")
        result = self.run_sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dark_vs.json", result.stderr)
        self.assertEqual(before, self.run_command("git", "rev-parse", "HEAD"))
        self.assertEqual(output_before, (self.root / "2026-dark.json").read_bytes())
        self.assertNotIn("changed=true", (self.base / "outputs").read_text())


if __name__ == "__main__":
    unittest.main()
