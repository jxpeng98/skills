"""Report completion and median times for a paired replay, without deciding adoption."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median


def timing(value, line):
    if value == "failed":
        return None
    try:
        number = float(value)
        if math.isfinite(number) and number >= 0:
            return number
    except ValueError:
        pass
    raise ValueError(f"line {line}: expected a nonnegative time or 'failed'")


def summarize(pairs):
    if not pairs:
        raise ValueError("no attempts")
    matched = [(a, b) for a, b in pairs if a is not None and b is not None]
    report = {"attempts": len(pairs), "both_completed": len(matched)}
    for i, name in enumerate(("baseline", "candidate")):
        times = [row[i] for row in pairs if row[i] is not None]
        report[name] = {
            "completed": len(times),
            "completion_rate": len(times) / len(pairs),
            "median_success": median(times) if times else None,
            "median_matched": median(row[i] for row in matched) if matched else None,
        }
    return report


def read_pairs(path):
    pairs = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, strict=True)
        if next(reader, None) != ["id", "baseline", "candidate"]:
            raise ValueError("expected header id,baseline,candidate")
        for row in reader:
            if len(row) != 3:
                raise ValueError(f"line {reader.line_num}: expected three fields")
            key, before, after = (field.strip() for field in row)
            if not key or key in pairs:
                raise ValueError(f"line {reader.line_num}: missing or duplicate attempt ID")
            pairs[key] = (timing(before, reader.line_num), timing(after, reader.line_num))
    return list(pairs.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="id,baseline,candidate with times or 'failed'")
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(read_pairs(args.csv)), indent=2, allow_nan=False))
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"{error}\n")
