#!/usr/bin/env python3
"""Phase 3D — print Swift llvm-cov JSON line-coverage totals as a CI annotation.

Usage: swift_coverage_summary.py [path/to/swift-cov-summary.json]
(the workflow runs this from DriveLink/ios after `swift test --enable-code-coverage`)

Accepts the llvm-cov export totals schema (`lines: {count, covered, percent}`)
as well as variants that carry an explicit `missed` key. Every failure path
must emit a `::error` annotation — a bare traceback would fail the step
silently in CI (annotations are the only observable channel there).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("swift-cov-summary.json")
    if not path.is_file():
        print(f"::error title=Swift coverage::summary not found: {path}")
        return 1
    raw = path.read_text()
    try:
        data = json.loads(raw)
        lines = data["data"][0]["totals"]["lines"]
        if "count" in lines and "covered" in lines:
            count = int(lines["count"])
            covered = int(lines["covered"])
        elif "missed" in lines:
            covered = int(lines.get("covered", 0))
            count = covered + int(lines["missed"])
        else:
            raise KeyError(f"lines totals keys: {sorted(lines)}")
        if "percent" in lines:
            pct = float(lines["percent"])
        else:
            pct = (covered * 100.0 / count) if count else 0.0
    except Exception as exc:  # noqa: BLE001 — must become a CI annotation
        head = raw[:300].replace("\n", " ")
        print(
            f"::error title=Swift coverage::cannot parse {path}: "
            f"{type(exc).__name__}: {exc}; head={head}"
        )
        return 1
    missed = count - covered
    msg = f"{pct:.1f}% ({covered}/{count}, missed {missed})"
    print(f"Swift line coverage: {msg}")
    print(f"::notice title=Swift line coverage::{msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
