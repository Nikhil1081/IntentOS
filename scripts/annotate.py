"""Turn pytest's XML report into GitHub annotations, so failures can be read without opening the log."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main() -> None:
    report = Path(sys.argv[1])
    if not report.exists():
        return
    bad = [(c, p) for c in ET.parse(report).iter("testcase") for p in c if p.tag in ("failure", "error")]
    lines = [f"{c.get('name')}: {(p.get('message') or '')[:350]}" for c, p in bad]
    for i in range(0, min(len(lines), 54), 6):  # GitHub shows ten annotations per step
        text = "\n".join(lines[i : i + 6])
        print("::error title=pytest::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"))


if __name__ == "__main__":
    main()
