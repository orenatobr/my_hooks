#!/usr/bin/env python3
"""Packages a plain VS Code extension folder as a .vsix, without vsce or npm.

A .vsix is a zip with ``[Content_Types].xml``, ``extension.vsixmanifest`` and
the extension files under ``extension/``. The code editors' ``--install-extension``
flag needs this form, because a copied folder has no install manifest.

Usage:
    build-vsix.py <extension-dir> <output.vsix>
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension=".json" ContentType="application/json"/>'
    '<Default Extension=".js" ContentType="application/javascript"/>'
    '<Default Extension=".vsixmanifest" ContentType="text/xml"/>'
    "</Types>\n"
)


def _manifest(pkg: dict[str, str]) -> str:
    """Builds ``extension.vsixmanifest`` from the extension's package.json."""
    name = pkg["name"]
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<PackageManifest Version="2.0.0" '
        'xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">'
        "<Metadata>"
        f'<Identity Language="en-US" Id={quoteattr(name)} '
        f"Version={quoteattr(pkg['version'])} Publisher={quoteattr(pkg['publisher'])}/>"
        f"<DisplayName>{escape(pkg.get('displayName', name))}</DisplayName>"
        f'<Description xml:space="preserve">{escape(pkg.get("description", ""))}</Description>'
        "</Metadata>"
        '<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>'
        "<Dependencies/>"
        '<Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" '
        'Path="extension/package.json" Addressable="true"/></Assets>'
        "</PackageManifest>\n"
    )


def build(ext_dir: Path, out: Path) -> Path:
    """Writes a .vsix for ``ext_dir`` to ``out``.

    Test files (``*.test.js``) are left out of the package.

    Args:
        ext_dir: Extension folder that contains ``package.json``.
        out: Path of the .vsix to create (overwritten if it exists).

    Returns:
        The ``out`` path.

    Raises:
        FileNotFoundError: If ``ext_dir`` has no ``package.json``.
    """
    pkg_file = ext_dir / "package.json"
    if not pkg_file.is_file():
        raise FileNotFoundError(f"no package.json in {ext_dir}")
    pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("extension.vsixmanifest", _manifest(pkg))
        for f in sorted(p for p in ext_dir.rglob("*") if p.is_file()):
            if f.name.endswith(".test.js"):
                continue
            z.write(f, f"extension/{f.relative_to(ext_dir).as_posix()}")
    return out


def main(argv: list[str]) -> int:
    """CLI entry point. Returns the process exit code."""
    if len(argv) != 3:
        sys.stderr.write(__doc__ or "")
        return 2
    build(Path(argv[1]), Path(argv[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
