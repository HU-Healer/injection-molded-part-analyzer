"""Bundle the pinned Windows OCP wheel and its two native DLL directories."""
from pathlib import Path
from PyInstaller.utils.hooks import get_package_paths, collect_submodules

package_base, package_dir = get_package_paths("OCP")
hiddenimports = collect_submodules("OCP")
binaries = []
for folder in ("cadquery_ocp.libs", "vtk.libs"):
    binaries.extend((str(path), folder) for path in (Path(package_base) / folder).glob("*.dll"))
