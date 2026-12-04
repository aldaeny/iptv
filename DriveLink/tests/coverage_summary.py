#!/usr/bin/env python3
"""Phase 3D — summarize JaCoCo XML reports and list critical coverage gaps.

Reads the XML reports produced by :app:jacocoTestReport in both Gradle
projects, prints per-project totals, emits GitHub Actions annotations, and
lists the worst-covered classes inside the security-critical packages so the
gaps can be closed with behavioral tests.

Exit codes:
  0 — both reports found and summarized
  1 — a report is missing (coverage was not produced — that is a failure of
      the coverage step, not of the tests themselves)
"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPORTS = [
    ("android-cast", Path("DriveLink/android/app/build/reports/jacoco/jacocoTestReport/jacocoTestReport.xml")),
    ("receiver", Path("DriveLink/receiver-dilink/app/build/reports/jacoco/jacocoTestReport/jacocoTestReport.xml")),
]

# Packages where a coverage regression is a security/reliability risk.
CRITICAL_PACKAGE_PREFIXES = (
    "app/drivelink/cast/core/session",
    "app/drivelink/cast/core/security",
    "app/drivelink/cast/core/protocol",
    "app/drivelink/cast/core/network",
    "app/drivelink/cast/core/streaming",
    "app/drivelink/receiver/protocol",
    "app/drivelink/receiver/security",
)

GAP_THRESHOLD = 60.0  # classes below this line-coverage rate are listed


def line_counter(elem: ET.Element) -> tuple[int, int]:
    for c in elem.findall("counter"):
        if c.get("type") == "LINE":
            return int(c.get("covered", "0")), int(c.get("missed", "0"))
    return 0, 0


def rate(covered: int, missed: int) -> float:
    total = covered + missed
    return 100.0 if total == 0 else 100.0 * covered / total


def main() -> int:
    missing = []
    grand_covered = grand_missed = 0
    gaps: list[tuple[float, str, str]] = []

    for name, path in REPORTS:
        if not path.is_file():
            missing.append(str(path))
            continue
        root = ET.parse(path).getroot()
        covered, missed = line_counter(root)
        grand_covered += covered
        grand_missed += missed
        pct = rate(covered, missed)
        print(f"{name}: line coverage {pct:.1f}% ({covered} covered, {missed} missed)")
        print(f"::notice title=Kotlin line coverage ({name})::{pct:.1f}% ({covered}/{covered + missed})")

        for pkg in root.findall("package"):
            pkg_name = pkg.get("name", "")
            if not pkg_name.startswith(CRITICAL_PACKAGE_PREFIXES):
                continue
            for cls in pkg.findall("class"):
                cname = cls.get("name", "")
                cc, cm = line_counter(cls)
                cpct = rate(cc, cm)
                if cpct < GAP_THRESHOLD and (cc + cm) > 0:
                    gaps.append((cpct, name, cname))

    if missing:
        for m in missing:
            print(f"::error title=Coverage report missing::{m}")
        return 1

    total_pct = rate(grand_covered, grand_missed)
    print(f"TOTAL Kotlin: {total_pct:.1f}% ({grand_covered}/{grand_covered + grand_missed})")
    print(f"::notice title=Kotlin line coverage (total)::{total_pct:.1f}% ({grand_covered}/{grand_covered + grand_missed})")

    if gaps:
        print(f"\nCritical-package classes below {GAP_THRESHOLD:.0f}% line coverage:")
        for pct, proj, cls in sorted(gaps):
            print(f"  {pct:5.1f}%  [{proj}] {cls}")
        top = sorted(gaps)[:10]
        summary = "; ".join(f"{cls}={pct:.0f}%" for pct, proj, cls in top)
        # One aggregated annotation: job logs are not readable from the API,
        # so the gap list must travel through the annotations channel.
        print(
            f"::notice title=Kotlin critical coverage gaps (<{GAP_THRESHOLD:.0f}%)::"
            f"{summary}"
        )
    else:
        print("\nNo critical-package class below the gap threshold.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
