"""Architecture-boundary tests.

The brief calls out two seams that absolutely must not leak:

  1. ifc_metadata_core/ never imports `bpy`. Tests run without Blender.
  2. bonsai_mcp_bridge/viewport.py is the ONLY file that imports `bpy`.

If a future change blurs either boundary, these tests should fail loudly
before review.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _python_files(pkg: str) -> list[pathlib.Path]:
    return list((ROOT / pkg).rglob("*.py"))


def _imports_bpy(path: pathlib.Path) -> bool:
    """Lightweight check: any line that imports bpy at module scope.

    We intentionally allow `import bpy` inside functions in dispatcher /
    socket_server (lazy imports), so we only flag top-level statements.
    """
    text = path.read_text()
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped == line:  # top-level (no leading whitespace)
            if re.match(r"^(from\s+bpy\b|import\s+bpy\b)", stripped):
                return True
    return False


def test_core_module_has_no_top_level_bpy_imports():
    offenders = [str(p) for p in _python_files("ifc_metadata_core") if _imports_bpy(p)]
    assert not offenders, f"core must not import bpy at module scope: {offenders}"


def test_core_module_has_no_bpy_imports_at_all():
    """Stricter check: not even inside a function. The core is supposed to
    be runnable with no Blender installed."""
    for path in _python_files("ifc_metadata_core"):
        text = path.read_text()
        # Allow the substring inside docstrings / comments. Look for actual
        # `import bpy` or `from bpy` tokens.
        for line in text.splitlines():
            stripped = line.split("#", 1)[0]  # drop trailing comments
            if re.search(r"\bimport\s+bpy\b", stripped) or re.search(r"\bfrom\s+bpy\b", stripped):
                raise AssertionError(f"{path} imports bpy: {line!r}")


def test_only_viewport_imports_bpy_at_module_scope():
    """In bonsai_mcp_bridge, only viewport.py should import bpy at the
    module top level. Other files may lazy-import it inside functions."""
    bridge_files = _python_files("bonsai_mcp_bridge")
    # __init__.py imports bpy at top level too, but with a try/except guard so
    # the package is still importable for static checks. Allow it explicitly.
    allowed_top_level = {"viewport.py", "__init__.py"}
    for path in bridge_files:
        if _imports_bpy(path) and path.name not in allowed_top_level:
            raise AssertionError(
                f"{path} imports bpy at module scope; only {allowed_top_level} "
                "are allowed to do so"
            )


def test_writer_uses_ifcopenshell_api_run_or_explicit_api_calls():
    """Spot-check the brief's most important rule: writes go through
    ifcopenshell.api.

    A passing test does NOT prove correctness, but it catches the obvious
    regression (someone adds `entity.Foo = ...` to writer.py)."""
    writer_path = ROOT / "ifc_metadata_core" / "writer.py"
    text = writer_path.read_text()
    assert "ifcopenshell.api" in text, "writer must call ifcopenshell.api"
    # Reject obvious direct mutations on common entity references.
    for pat in [r"\bentity\.[A-Z]\w*\s*=", r"\bproduct\.[A-Z]\w*\s*="]:
        assert not re.search(pat, text), (
            f"writer.py contains direct attribute mutation matching {pat!r}; "
            "use ifcopenshell.api instead"
        )
