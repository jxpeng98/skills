"""Compare the ordered level-two headings in an explicit PR template and draft."""
import argparse
import re
from pathlib import Path


def headings(text):
    result = []
    fence = None
    comment = False
    for line in text.splitlines():
        if fence is not None:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            continue
        if comment:
            _, closed, line = line.partition("-->")
            if not closed:
                continue
            comment = False
        if line.lstrip().startswith("<!--"):
            _, closed, line = line.partition("-->")
            if not closed:
                comment = True
                continue
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening[1]
            continue
        heading = re.match(r"^ {0,3}##[ \t]+(.+?)\s*$", line)
        if heading:
            result.append(re.sub(r"\s+#+$", "", heading[1]).strip())
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("draft", type=Path)
    args = parser.parse_args()
    expected = headings(args.template.read_text(encoding="utf-8"))
    actual = headings(args.draft.read_text(encoding="utf-8"))
    if not expected:
        parser.exit(2, "Template contains no level-two ATX headings.\n")
    if actual != expected:
        parser.exit(1, f"Expected {expected!r}, found {actual!r}.\n")
