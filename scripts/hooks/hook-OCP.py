"""Collect the pinned CAD kernel and its native VTK dependency closure."""
from pathlib import Path

import pefile
from PyInstaller.utils.hooks import get_package_paths, collect_submodules

package_base, package_dir = get_package_paths("OCP")
hiddenimports = collect_submodules("OCP")
base = Path(package_base)
cad = list((base / "cadquery_ocp.libs").glob("*.dll"))
vtk = {p.name.lower(): p for p in (base / "vtk.libs").glob("*.dll")}
pending = [*cad, *Path(package_dir).glob("*.pyd")]
selected = set()
while pending:
    with pefile.PE(str(pending.pop()), fast_load=True) as image:
        image.parse_data_directories(directories=[1, 13])  # imports and delay imports
        for kind in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            for item in getattr(image, kind, ()):
                dll = vtk.get(item.dll.decode("ascii").lower())
                if dll and dll not in selected:
                    selected.add(dll)
                    pending.append(dll)
if not selected or not cad:
    raise ValueError("Missing native OCP/VTK dependencies")
binaries = [(str(p), p.parent.name) for p in sorted([*cad, *selected])]
