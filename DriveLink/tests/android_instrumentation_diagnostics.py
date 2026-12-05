#!/usr/bin/env python3
"""Report real instrumentation failures in CI annotations without masking exit status."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def annotate(text: str) -> None:
    escaped = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print("::error title=Android instrumentation::" + escaped, flush=True)


def main() -> None:
    log, root = Path(sys.argv[1]), Path(sys.argv[2])
    count = 0
    for path in root.rglob("*.xml") if root.exists() else []:
        try:
            doc = ET.parse(path)
            for case in doc.iter("testcase"):
                for failure in case.findall("failure") + case.findall("error"):
                    text = f"{case.get('classname', '')}.{case.get('name', '')}: {failure.get('message', '')}\n{failure.text or ''}"
                    annotate(text[:5000]); count += 1
        except ET.ParseError:
            continue
    if len(sys.argv) > 3:
        fixture = Path(sys.argv[3])
        if fixture.is_file():
            lines = fixture.read_text(errors="replace").splitlines()
            if lines:
                annotate("Go fixture diagnostics:\n" + "\n".join(lines[-25:])[-4000:])
    if not count and log.is_file():
        lines = log.read_text(errors="replace").splitlines()
        relevant = [line for line in lines if any(token in line for token in
                    (" FAILED", "Exception", "Error", "error:", "What went wrong", "Caused by:", "failed"))]
        annotate("\n".join(relevant[-35:] or lines[-35:])[-5000:])


if __name__ == "__main__":
    main()
