"""Check planned activities and transitions against a session's available minutes."""
import argparse


def minutes(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("minutes must be nonnegative")
    return number


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("available", type=minutes)
    parser.add_argument("durations", nargs="+", type=minutes)
    args = parser.parse_args()
    total = sum(args.durations)
    if total > args.available:
        parser.exit(1, f"planned {total} minutes in a {args.available}-minute session\n")
