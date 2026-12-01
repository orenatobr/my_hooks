"""Tests for ide/build-vsix.py (packages a VS Code extension folder as a .vsix)."""

from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "build_vsix", REPO / "ide" / "build-vsix.py"
)
assert SPEC and SPEC.loader
build_vsix = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_vsix)


@pytest.fixture()
def ext(tmp_path: Path) -> Path:
    """A minimal extension folder."""
    folder = tmp_path / "ext"
    folder.mkdir()
    (folder / "package.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "publisher": "acme",
                "version": "1.2.3",
                "displayName": "Demo",
                "description": "A & B",
            }
        ),
        encoding="utf-8",
    )
    (folder / "extension.js").write_text(
        "exports.activate = () => {};\n", encoding="utf-8"
    )
    (folder / "extension.test.js").write_text("// test\n", encoding="utf-8")
    return folder


def test_layout_has_manifest_content_types_and_extension_files(
    ext: Path, tmp_path: Path
) -> None:
    out = tmp_path / "demo.vsix"
    build_vsix.build(ext, out)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        assert {
            "[Content_Types].xml",
            "extension.vsixmanifest",
            "extension/package.json",
            "extension/extension.js",
        } <= names
        manifest = z.read("extension.vsixmanifest").decode("utf-8")
    assert 'Id="demo"' in manifest
    assert 'Version="1.2.3"' in manifest
    assert 'Publisher="acme"' in manifest
    assert "A &amp; B" in manifest  # XML-escaped


def test_tests_are_not_shipped(ext: Path, tmp_path: Path) -> None:
    out = tmp_path / "demo.vsix"
    build_vsix.build(ext, out)
    with zipfile.ZipFile(out) as z:
        assert not any(n.endswith(".test.js") for n in z.namelist())


def test_missing_package_json_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build_vsix.build(tmp_path, tmp_path / "x.vsix")
