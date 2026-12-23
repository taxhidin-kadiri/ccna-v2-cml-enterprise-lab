#!/usr/bin/env python3
"""Check relative links and anchors-free file targets in every tracked Markdown file.

External http(s) links are only checked for shape (offline CI, no network guarantees);
`--external` lists them. Exit 1 when a relative link points to a missing file.
"""
import re
import subprocess
import sys
from pathlib import Path

LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|!\[[^\]]*\]\(([^)\s]+)\)")


def main() -> int:
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    files = subprocess.check_output(["git", "ls-files", "-z", "--", "*.md"], cwd=root, text=True).split("\0")
    bad, checked, external = [], 0, set()
    for name in filter(None, files):
        path = root / name
        if not path.exists():
            continue
        in_fence = False
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
            if in_fence:
                continue
            for m in LINK.finditer(re.sub(r"`[^`]*`", "", line)):
                target = (m.group(1) or m.group(2)).split("#")[0]
                if not target or target.startswith(("mailto:", "#")):
                    continue
                if target.startswith(("http://", "https://")):
                    external.add(target)
                    continue
                checked += 1
                if not (path.parent / target).resolve().exists():
                    bad.append(f"{name}:{no}: missing {target}")
    if "--external" in sys.argv:
        print("\n".join(sorted(external)))
    for b in bad:
        print("LINK FAIL", b)
    print(f"links: {checked} relative links checked, {len(external)} external links not fetched, {len(bad)} broken")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
