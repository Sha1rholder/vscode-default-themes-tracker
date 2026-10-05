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
from scripts.upstream_changes import collect_changes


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
    shutil.copy2(ROOT / "scripts" / "upstream_changes.py", root / "scripts")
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
        self.run_command("git", "-C", str(self.upstream), "add", ".")
        self.run_command("git", "-C", str(self.upstream), "-c", "user.name=Test",
                         "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "Upstream")
        workflow = (ROOT / ".github" / "workflows" / "sync.yml").read_text()
        block = workflow.split("      - name: Mirror and push themes\n", 1)[1]
        self.shell = textwrap.dedent(block.split("        run: |\n", 1)[1].split("\n  notify:", 1)[0])
        notification = workflow.split("      - name: Notify through the tracking issue\n", 1)[1]
        self.notify_shell = textwrap.dedent(notification.split("        run: |\n", 1)[1])

    def run_command(self, *command):
        return subprocess.run(command, cwd=self.root, env=self.env,
                              text=True, capture_output=True, check=True).stdout.strip()

    def run_sync(self):
        return subprocess.run(["bash", "-c", self.shell], cwd=self.root, env=self.env,
                              text=True, capture_output=True)

    def outputs(self):
        return dict(line.split("=", 1) for line in (self.base / "outputs").read_text().splitlines())

    def upstream_commit(self, subject):
        self.run_command("git", "-C", str(self.upstream), "add", ".")
        self.run_command("git", "-C", str(self.upstream), "-c", "user.name=Test",
                         "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", subject)
        return self.run_command("git", "-C", str(self.upstream), "rev-parse", "HEAD")

    def record_snapshot(self, sha=None, legacy=True):
        sha = sha or self.run_command("git", "-C", str(self.upstream), "rev-parse", "HEAD")
        label = sha if legacy else f"upstream HEAD: {sha}"
        self.run_command("git", "commit", "--allow-empty", "-m",
                         f"chore: sync VS Code default themes ({label})")
        return sha

    def make_generated_theme_stale(self):
        (self.root / "2026-dark.json").write_text("{}\n")
        self.run_command("git", "add", "2026-dark.json")
        self.run_command("git", "commit", "-m", "Stale generated theme")

    def render_notification(self, outputs, result="success"):
        # Execute the actual notification step, with all GitHub API calls local.
        mock_bin = self.base / "bin"
        mock_bin.mkdir(exist_ok=True)
        mock_gh = mock_bin / "gh"
        mock_gh.write_text('#!/bin/bash\nif [[ "$*" == *"--method GET"* ]]; then\n'
                           '  echo "[[]]"\nelse\n  cat > "$RUNNER_TEMP/request.json"\nfi\n')
        mock_gh.chmod(0o755)
        env = dict(self.env, PATH=f"{mock_bin}{os.pathsep}{self.env['PATH']}",
                   RUNNER_TEMP=str(self.base), NOTIFY_USER="Test", SYNC_RESULT=result,
                   GITHUB_SERVER_URL="https://github.com", GITHUB_REPOSITORY="test/tracker",
                   RUN_URL="https://github.com/test/tracker/actions/runs/1",
                   UPSTREAM_SHA=outputs.get("upstream_sha", ""),
                   PREVIOUS_UPSTREAM_SHA=outputs.get("previous_upstream_sha", ""),
                   UPSTREAM_COMMITS_JSON=outputs.get("upstream_commits_json", ""),
                   COMMIT_SHA=outputs.get("commit_sha", ""), FILES_JSON=outputs.get("files_json", ""))
        process = subprocess.run(["bash", "-c", self.notify_shell], cwd=self.root, env=env,
                                 text=True, capture_output=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads((self.base / "request.json").read_text())["body"]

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

    def test_theme_commit_is_attributed_instead_of_unrelated_head(self):
        previous = self.record_snapshot()
        # Non-sync commits between snapshots must not erase the baseline.
        self.run_command("git", "commit", "--allow-empty", "-m", "Update generator")
        source = self.upstream / "extensions/theme-defaults/themes"
        (source / "nested").mkdir()
        (source / "nested/new.json").write_text('{"name": "New"}\n')
        (source / "nested/remove.json").write_text("{}\n")
        added = self.upstream_commit('Add theme with `quotes` and @someone')
        (source / "nested/remove.json").unlink()
        deleted = self.upstream_commit("Remove theme")
        (self.upstream / "unrelated.txt").write_text("Unrelated fix\n")
        head = self.upstream_commit("Fix memory leak")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        outputs = self.outputs()
        self.assertEqual(outputs["previous_upstream_sha"], previous)
        self.assertEqual(outputs["upstream_sha"], head)
        self.assertEqual([commit["sha"] for commit in json.loads(outputs["upstream_commits_json"])],
                         [added, deleted])
        self.assertIn(f"upstream HEAD: {head}", self.run_command("git", "log", "-1", "--format=%s"))
        body = self.render_notification(outputs)
        self.assertIn(f"/compare/{previous}...{head}", body)
        self.assertIn(f"/commit/{added}", body)
        self.assertIn(f"/commit/{deleted}", body)
        self.assertIn("`Add theme with 'quotes' and @someone`", body)
        self.assertIn("上游版本（同步时的HEAD）", body)
        self.assertNotIn("Fix memory leak", body)
        self.assertNotIn("- 上游提交：", body)

        # The new subject format becomes the baseline for the next changed run.
        (source / "nested/new.json").write_text('{"name": "Changed"}\n')
        next_theme = self.upstream_commit("Change theme again")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outputs()["previous_upstream_sha"], head)
        self.assertEqual([commit["sha"] for commit in json.loads(self.outputs()["upstream_commits_json"])],
                         [next_theme])

    def test_unchanged_run_preserves_range_until_next_theme_change(self):
        previous = self.record_snapshot()
        self.upstream_commit("Unrelated HEAD on unchanged run")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outputs()["changed"], "false")
        source = self.upstream / "extensions/theme-defaults/themes/new.json"
        source.write_text("{}\n")
        changed = self.upstream_commit("Add theme after unchanged run")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outputs()["previous_upstream_sha"], previous)
        self.assertEqual([commit["sha"] for commit in json.loads(self.outputs()["upstream_commits_json"])],
                         [changed])

    def test_generated_only_change_does_not_attribute_unrelated_commits(self):
        self.record_snapshot(legacy=False)
        self.upstream_commit("Unrelated upstream change")
        self.make_generated_theme_stale()
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.outputs()["upstream_commits_json"]), [])
        body = self.render_notification(self.outputs())
        self.assertIn("没有修改默认主题目录的上游提交", body)
        self.assertNotIn("Unrelated upstream change", body)

    def test_first_sync_does_not_invent_attribution(self):
        self.make_generated_theme_stale()
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        outputs = self.outputs()
        self.assertEqual(outputs["previous_upstream_sha"], "")
        self.assertEqual(json.loads(outputs["upstream_commits_json"]), [])
        body = self.render_notification(outputs)
        self.assertIn("首次同步", body)
        self.assertNotIn("/compare/", body)

    def test_missing_or_diverged_upstream_blocks_commit(self):
        original = self.run_command("git", "-C", str(self.upstream), "rev-parse", "HEAD")
        for sha in ("0" * 40, self.upstream_commit("Future snapshot")):
            with self.subTest(sha=sha):
                self.record_snapshot(sha)
                self.run_command("git", "-C", str(self.upstream), "checkout", original)
                self.make_generated_theme_stale()
                before = self.run_command("git", "rev-parse", "HEAD")
                result = self.run_sync()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Cannot establish upstream range", result.stderr)
                self.assertEqual(before, self.run_command("git", "rev-parse", "HEAD"))

    def test_equal_upstream_snapshots_have_no_theme_commits(self):
        sha = self.record_snapshot()
        self.assertEqual(collect_changes(self.root), {"previous_sha": sha, "commits": []})

    def test_notification_failure_does_not_need_attribution_outputs(self):
        body = self.render_notification({}, result="failure")
        self.assertIn("同步失败", body)
        self.assertIn("查看失败步骤", body)

    def test_large_commit_list_is_truncated_with_range_link(self):
        outputs = {"upstream_sha": "b" * 40, "previous_upstream_sha": "a" * 40,
                   "files_json": json.dumps("M\tthemes/test.json\n"),
                   "upstream_commits_json": json.dumps([
                       {"sha": f"{index:040x}", "subject": f"Theme change {index}"}
                       for index in range(60)
                   ])}
        body = self.render_notification(outputs)
        self.assertIn("提交清单已截断", body)
        self.assertIn("/compare/", body)
        self.assertIn("`Theme change 49`", body)
        self.assertNotIn("`Theme change 50`", body)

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
