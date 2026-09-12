#!/usr/bin/env python3
"""Flatten the four dark themes into a standalone, strict JSON theme."""

import copy
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
THEME_FILES = ("dark_vs.json", "dark_plus.json", "dark_modern.json", "2026-dark.json")
METADATA = {"$schema", "name", "include"}


def parse_jsonc(text):
    """Remove JSONC comments/trailing commas without changing string contents."""
    chars = list(text)
    decoder = json.JSONDecoder()
    i = 0
    while i < len(text):
        if text[i] == '"':
            _, i = decoder.raw_decode(text, i)
            continue
        if text.startswith("//", i):
            end = i + 2
            while end < len(text) and text[end] not in "\r\n":
                end += 1
        elif text.startswith("/*", i):
            closing = text.find("*/", i + 2)
            if closing == -1:
                raise json.JSONDecodeError("Unterminated block comment", text, i)
            end = closing + 2
        else:
            i += 1
            continue
        for pos in range(i, end):
            if chars[pos] not in "\r\n":
                chars[pos] = " "
        i = end

    # Strings are single tokens, so punctuation inside them cannot be removed.
    clean = "".join(chars)
    tokens = list(re.finditer(r'"(?:\\.|[^"\\])*"|[^\s]', clean))
    for index, token in enumerate(tokens):
        if (
            token.group() == ","
            and 0 < index < len(tokens) - 1
            and tokens[index - 1].group() not in ("[", "{", ",", ":")
            and tokens[index + 1].group() in ("]", "}")
        ):
            chars[token.start()] = " "

    def reject_constant(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    return json.loads("".join(chars), parse_constant=reject_constant)


def read_theme(path):
    try:
        theme = parse_jsonc(path.read_text(encoding="utf-8-sig"))
        if not isinstance(theme, dict):
            raise ValueError("Theme must be a JSON object")
        if "tokenColors" in theme and not isinstance(theme["tokenColors"], list):
            raise ValueError("tokenColors must be an array to flatten this theme")
        return theme
    except (OSError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error


def fill_missing(source, target):
    """Recursively inherit missing object keys; existing values remain intact."""
    result = copy.deepcopy(target)
    for key, value in source.items():
        if key not in result:
            result[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key] = fill_missing(value, result[key])
    return result


def merge_theme(source, target):
    inherited = {key: value for key, value in source.items() if key not in METADATA}
    result = fill_missing(inherited, target)
    # VS Code loads the included theme first, then appends the child's rules.
    if "tokenColors" in source or "tokenColors" in target:
        result["tokenColors"] = copy.deepcopy(
            source.get("tokenColors", []) + target.get("tokenColors", [])
        )
    result.pop("include", None)
    return result


def build_theme(root=ROOT):
    result = {}
    for filename in THEME_FILES:
        result = merge_theme(result, read_theme(root / "themes" / filename))
    return result


def main():
    output = ROOT / "2026-dark.json"
    try:
        content = json.dumps(build_theme(), ensure_ascii=False, indent="\t", allow_nan=False) + "\n"
        output.write_text(content, encoding="utf-8")
    except (OSError, ValueError) as error:
        print(f"Theme generation failed: {error}", file=sys.stderr)
        return 1
    print(f"Generated {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
