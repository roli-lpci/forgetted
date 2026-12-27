"""Every file that states the version must agree with pyproject.toml."""

import re
from pathlib import Path

import pytest

import forgetted

ROOT = Path(__file__).resolve().parent.parent


def _find(name, pattern):
    match = re.search(pattern, (ROOT / name).read_text(encoding="utf-8"), re.MULTILINE)
    assert match, f"no version found in {name}"
    return match.group(1)


@pytest.mark.skipif(not (ROOT / "CITATION.cff").exists(), reason="source archives omit these files")
def test_version_is_consistent():
    version = _find("pyproject.toml", r'^version = "([^"]+)"')
    assert forgetted.__version__ == version
    assert _find("CHANGELOG.md", r"^## \[(\d[^\]]*)\]") == version
    assert _find("CITATION.cff", r'^version: "([^"]+)"') == version
    assert _find("codemeta.json", r'"version": "([^"]+)"') == version
    assert _find("codemeta.json", r"pypi\.org/project/forgetted/([^/]+)/") == version
    assert _find(".zenodo.json", r'"version": "([^"]+)"') == version
