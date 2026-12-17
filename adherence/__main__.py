"""Read one trace per line and never execute its contents."""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import nullcontext
from typing import Iterable

from .core import Evaluation, TraceError, evaluate
from .report import as_json, markdown


def _unique_fields(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise TraceError("duplicate JSON field")
    return obj


def load(lines: Iterable[str]) -> list[Evaluation]:
    runs: list[Evaluation] = []
    seen = set()
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            run = evaluate(json.loads(line, object_pairs_hook=_unique_fields))
            if run.case in seen:
                raise TraceError("duplicate case ID")
        except (ValueError, RecursionError) as exc:
            raise TraceError(f"line {n}: {exc}") from exc
        seen.add(run.case)
        runs.append(run)
    if not runs:
        raise TraceError("no traces found")
    return runs


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit synthetic or normalized JSONL traces.")
    parser.add_argument("input", help="UTF-8 JSONL file, or - for standard input")
    parser.add_argument("--json", action="store_true", help="emit machine-readable results")
    parser.add_argument("--check", action="store_true", help="exit 1 if any check fails")
    args = parser.parse_args()
    try:
        stream = nullcontext(sys.stdin) if args.input == "-" else open(args.input, encoding="utf-8")
        with stream as lines:
            runs = load(lines)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(as_json(runs), indent=2) if args.json else markdown(runs))
    return int(args.check and any(not r.passed for r in runs))


if __name__ == "__main__":
    raise SystemExit(main())
