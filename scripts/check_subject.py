"""Validate a Conventional Commit header on stdin using the default types."""
import re
import sys

TYPES = {"feat", "fix", "docs", "style", "refactor", "perf", "test", "build", "ci", "chore", "revert"}


def valid(header):
    match = re.fullmatch(r"([a-z]+)(?:\([^()\r\n]+\))?!?: (\S(?:.*\S)?)", header)
    return bool(match and match[1] in TYPES and not header.endswith("."))


if __name__ == "__main__":
    if not valid(sys.stdin.readline().rstrip("\r\n")):
        sys.exit(f"Expected type(scope): subject, no trailing period, type in {sorted(TYPES)}.")
