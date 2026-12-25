# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from runpy import run_path
from PyInstaller.utils.win32 import versioninfo as vi

root = Path(SPECPATH)
# Use the same version as the Qt title, including a fourth field for Windows.
release = run_path(str(root / "src/ima/__init__.py"))["__version__"] + ".0"
parts = tuple(map(int, release.split(".")))
workbench_version = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=parts, prodvers=parts),
    kids=[
        vi.StringFileInfo([vi.StringTable("080404B0", [
            vi.StringStruct("FileDescription", "注塑零件分析工具 · 三维工作台"),
            vi.StringStruct("ProductName", "注塑零件分析工具"),
            vi.StringStruct("FileVersion", release),
            vi.StringStruct("ProductVersion", release),
        ])]),
        vi.VarFileInfo([vi.VarStruct("Translation", [0x0804, 1200])]),
    ],
)

a = Analysis(
    [str(root / "scripts" / "launcher.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=[(str(root / "src/ima/resources/icons"), "ima/resources/icons")],
    hiddenimports=[],
    hookspath=[str(root / "scripts" / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["vtk", "vtkmodules", "tkinter", "matplotlib", "PIL", "IPython", "PyQt5", "PyQt6", "PySide6.QtTest", "PySide6.QtNetwork", "PySide6.QtOpenGL",
              "ima.smoke", *("ima." + p.stem for p in (root/"src/ima").glob("*verification*.py"))],
    noarchive=False,
)
# Qt's generic hooks collect optional plugins and their dependencies.
# Keep only the native libraries used by the Windows viewer.
allowed = {"qt6core", "qt6gui", "qt6widgets", "qt6svg"}
# Packaged app uses native WGL, Qt Widgets, SVG/PNG assets and Windows dialogs.
# This list is shared with hash-guarded cleanup of the previous installation.
omit_qt = run_path(str(root / "scripts" / "runtime_files.py"))["omit_qt"]
a.datas = [item for item in a.datas if not omit_qt(Path(item[0]))]
def runtime_only(entry):
    if omit_qt(Path(entry[0])):
        return False
    name = Path(entry[0]).stem.lower()
    if name.startswith('qt6') and entry[0].lower().endswith('.dll'):
        return name in allowed
    return name not in {'qtvirtualkeyboardplugin', 'qpdf', 'qttest', 'opengl32sw'}

a.binaries = [item for item in a.binaries if runtime_only(item)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name="注塑零件分析工具", debug=False, bootloader_ignore_signals=False,
          version=workbench_version, strip=False, upx=False, console=False, disable_windowed_traceback=False,
          icon=str(root / "src/ima/resources/icons/app.ico"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
               name="workbench")
