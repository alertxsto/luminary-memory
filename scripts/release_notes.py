"""Print the CHANGELOG section for one version, to use as the GitHub release body.

A release must never ship with an empty body. This exits non-zero when the section is
missing, empty, or still holds the placeholder the bump script writes.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PLACEHOLDER = "_(fill in)_"


def section(changelog: str, version: str) -> str:
    match = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog, re.DOTALL | re.MULTILINE)
    if not match:
        raise SystemExit(f"CHANGELOG.md has no section for {version}")
    body = match.group(1).strip()
    if not body or PLACEHOLDER in body:
        raise SystemExit(f"CHANGELOG.md section for {version} is empty or still a placeholder")
    return body


if __name__ == "__main__":
    print(section(Path(sys.argv[2] if len(sys.argv) > 2 else "CHANGELOG.md").read_text(encoding="utf-8"), sys.argv[1]))
