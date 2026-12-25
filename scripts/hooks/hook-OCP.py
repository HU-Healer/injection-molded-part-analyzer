"""The viewer uses OCCT AIS/WGL directly, without the VTK bridge."""
from pathlib import Path

from PyInstaller.utils.hooks import get_package_paths, collect_submodules

base, package = get_package_paths("OCP")
libs = Path(base) / "cadquery_ocp_novtk.libs"
if not libs.is_dir() or (Path(base) / "cadquery_ocp.libs").exists():
    raise ValueError("Use a clean environment with cadquery-ocp-novtk only")
hiddenimports = collect_submodules("OCP")
binaries = [(str(dll), libs.name) for dll in sorted(libs.glob("*.dll"))]
