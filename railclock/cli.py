"""Evaluate a payment rail profile for an offset-aware instant."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from .core import Rail, parse_instant


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    args = parser.parse_args(argv)
    try:
        with args.scenario.open("rb") as f:
            raw = f.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("oversize")
        spec = json.loads(raw)
        if not isinstance(spec, dict) or set(spec) != {"profile", "instant", "lookahead_days"}:
            raise ValueError("unexpected fields")
        result = Rail(spec["profile"]).evaluate(parse_instant(spec["instant"]), lookahead_days=spec["lookahead_days"])
        print(json.dumps(asdict(result), indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        print("Invalid scenario, rule profile or timezone data unavailable.", file=sys.stderr)
        return 2
