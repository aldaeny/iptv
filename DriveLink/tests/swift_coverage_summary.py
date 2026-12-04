#!/usr/bin/env python3
"""Phase 3D — print Swift llvm-cov JSON line-coverage totals as a CI annotation.

Usage: swift_coverage_summary.py [path/to/swift-cov-summary.json]
(the workflow runs this from DriveLink/ios after `swift test --enable-code-coverage`)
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
        totals = data["data"][0]["totals"]["lines"]
    except Exception as exc:  # noqa: BLE001 — must become a CI annotation
        head = raw[:300].replace("\n", " ")
        print(
            f"::error title=Swift coverage::cannot parse {path}: "
            f"{type(exc).__name__}: {exc}; head={head}"
        )
        return 1
    pct = totals["percent"]
    covered = totals["covered"]
    missed = totals["missed"]
    msg = f"{pct:.1f}% ({covered}/{covered + missed})"
    print(f"Swift line coverage: {msg}")
    print(f"::notice title=Swift line coverage::{msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
