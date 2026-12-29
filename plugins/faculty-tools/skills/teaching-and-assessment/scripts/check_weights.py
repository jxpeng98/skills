"""Compare rubric weights to the requested total using exact decimal arithmetic."""
import argparse
from fractions import Fraction
from decimal import Decimal, InvalidOperation


def weight(value):
    try:
        n = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"invalid weight: {value}") from None
    if not n.is_finite() or n < 0:
        raise argparse.ArgumentTypeError("weights must be finite and nonnegative")
    return n


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("total", type=weight)
    p.add_argument("weights", type=weight, nargs="+")
    args = p.parse_args()
    actual = sum(Fraction(n) for n in args.weights)
    if actual != args.total:
        p.exit(1, f"weights add to {actual}, expected {args.total}\n")
