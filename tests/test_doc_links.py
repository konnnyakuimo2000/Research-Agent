"""Relative links in the Markdown files point to files that exist (scripts/check_links.py)."""
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_links", ROOT / "scripts" / "check_links.py")
check_links = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_links)


def test_the_repository_has_no_broken_relative_links():
    assert check_links.broken_links(ROOT) == []


def test_a_broken_link_is_found_and_web_links_code_and_anchors_are_skipped(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "there.md").write_text("# There\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(
        "[ok](docs/there.md#there) [web](https://example.com/x) [top](#top) `[code](nope.md)`\n"
        "![img](docs/missing.png)\n"
        "```\n[fenced](nope.md)\n```\n"
        '<img src="docs/gone.svg">\n', encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    assert check_links.broken_links(tmp_path) == ["README.md:2: docs/missing.png", "README.md:6: docs/gone.svg"]
