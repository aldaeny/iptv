#!/usr/bin/env python3
"""Count executed Android unit test cases from the three Gradle XML result sets."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

TASKS = (
    ("sender standard", Path("DriveLink/android/app/build/test-results/testStandardDebugUnitTest")),
    ("sender fullTouch", Path("DriveLink/android/app/build/test-results/testFullTouchDebugUnitTest")),
    ("receiver", Path("DriveLink/receiver-dilink/app/build/test-results/testDebugUnitTest")),
)


def main() -> int:
    total_pass = total_fail = total_skip = 0
    for label, directory in TASKS:
        files = sorted(directory.glob("TEST-*.xml"))
        if not files:
            print(f"::error title=Android unit test results missing::{label}: {directory}")
            return 1
        passed = failed = skipped = 0
        for file in files:
            root = ET.parse(file).getroot()
            for case in root.iter("testcase"):
                if case.find("failure") is not None or case.find("error") is not None:
                    failed += 1
                elif case.find("skipped") is not None:
                    skipped += 1
                else:
                    passed += 1
        if passed + failed + skipped == 0:
            print(f"::error title=Android unit test results empty::{label}")
            return 1
        total_pass += passed
        total_fail += failed
        total_skip += skipped
        print(f"::notice title=Android unit tests ({label})::passed={passed}; failed={failed}; skipped={skipped}")
    print(f"::notice title=Android unit tests (total task executions)::passed={total_pass}; failed={total_fail}; skipped={total_skip}")
    return int(total_fail != 0)


if __name__ == "__main__":
    sys.exit(main())
