#!/usr/bin/env python3
"""Find default-theme commits since the last recorded upstream snapshot."""

import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
THEMES_PATH = "extensions/theme-defaults/themes/"
SYNC_SUBJECT = re.compile(
    r"^chore: sync VS Code default themes \((?:upstream HEAD: )?([0-9a-f]{40})\)$"
)


def git(repository, *args):
    return subprocess.run(
        ["git", "-C", str(repository), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def collect_changes(tracker=ROOT, upstream=None):
    upstream = upstream or tracker / ".upstream"
    current = git(upstream, "rev-parse", "HEAD")
    previous = ""
    # Accept legacy subjects so existing repositories need no manual migration.
    for subject in git(tracker, "log", "--first-parent", "--format=%s").splitlines():
        match = SYNC_SUBJECT.fullmatch(subject)
        if match:
            previous = match[1]
            break

    if not previous:
        return {"previous_sha": "", "commits": []}
    try:
        git(upstream, "cat-file", "-e", f"{previous}^{{commit}}")
        git(upstream, "merge-base", "--is-ancestor", previous, current)
    except subprocess.CalledProcessError as error:
        raise ValueError(
            f"Cannot establish upstream range {previous}..{current}; "
            "the previous snapshot is missing or is not an ancestor of HEAD"
        ) from error

    log = git(upstream, "log", "--reverse", "--format=%H %s",
              f"{previous}..{current}", "--", THEMES_PATH)
    commits = []
    for line in log.splitlines():
        sha, _, subject = line.partition(" ")
        commits.append({"sha": sha, "subject": subject})
    return {"previous_sha": previous, "commits": commits}


def main():
    try:
        print(json.dumps(collect_changes(), ensure_ascii=False))
    except (subprocess.CalledProcessError, ValueError) as error:
        print(f"Upstream attribution failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
