"""Check that relative links in the repository's Markdown files point to files that exist.

Web links (http, https, mailto) and same-page anchors are not checked, so the check needs no network.
Usage: python scripts/check_links.py   (from the repository root; exit code 1 when a link is broken)
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|<img\s[^>]*src=\"([^\"]+)\"")
FENCE = re.compile(r"^\s*(```|~~~)")
SKIP = ("http://", "https://", "mailto:", "#", "data:")


def markdown_files(root: Path) -> list[Path]:
    out = subprocess.run(["git", "ls-files", "*.md"], cwd=root, capture_output=True, text=True, check=True).stdout
    return [root / p for p in out.splitlines() if p and (root / p).is_file()]


def broken_links(root: Path) -> list[str]:
    problems = []
    for md in markdown_files(root):
        fenced = False
        for n, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
            if FENCE.match(line):
                fenced = not fenced
            if fenced:
                continue
            for m in LINK.finditer(re.sub(r"`[^`]*`", "", line)):
                target = m.group(1) or m.group(2)
                if target.startswith(SKIP):
                    continue
                path = unquote(target.split("#", 1)[0].split("?", 1)[0])
                if not path:
                    continue
                resolved = (root / path.lstrip("/")) if path.startswith("/") else (md.parent / path)
                if not resolved.exists():
                    problems.append(f"{md.relative_to(root).as_posix()}:{n}: {target}")
    return problems


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = broken_links(root)
    for p in problems:
        print(f"broken link: {p}")
    print(f"{len(problems)} broken link(s)" if problems else "all relative links resolve")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
