import pytest

from scripts.release_notes import section

LOG = "# Changelog\n\n## [Unreleased]\n\n## [0.2.0] - 2026-01-02\n\n### Fixed\n\n- A fix.\n\n## [0.1.0] - 2026-01-01\n\n- First.\n"


def test_returns_only_the_requested_section():
    assert section(LOG, "0.2.0") == "### Fixed\n\n- A fix."
    assert section(LOG, "0.1.0") == "- First."


@pytest.mark.parametrize("log", [LOG, "## [0.3.0] - x\n\n### Added\n\n- _(fill in)_\n", "## [0.3.0] - x\n\n## [0.2.0] - y\n\n- ok\n"])
def test_refuses_a_missing_empty_or_placeholder_section(log):
    with pytest.raises(SystemExit):
        section(log, "0.3.0")


def test_changelog_has_one_section_per_version():
    # bump-version.sh writes a placeholder section; renaming [Unreleased] on top of it leaves two
    # headings and release_notes.py then reads the placeholder (0.3.10 shipped without notes that way).
    from collections import Counter
    from pathlib import Path
    headings = [line for line in Path("CHANGELOG.md").read_text(encoding="utf-8").splitlines() if line.startswith("## [")]
    assert [h for h, n in Counter(h.split("]")[0] for h in headings).items() if n > 1] == []
