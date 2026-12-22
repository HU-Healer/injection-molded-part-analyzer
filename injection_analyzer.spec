# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH)
a = Analysis(
    [str(root / "scripts" / "launcher.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=[(str(root / "src/ima/resources/icons"), "ima/resources/icons")],
    hiddenimports=[],
    hookspath=[str(root / "scripts" / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PIL", "IPython", "PyQt5", "PyQt6", "PySide6.QtTest",
              "ima.smoke", *("ima." + p.stem for p in (root/"src/ima").glob("*verification*.py"))],
    noarchive=False,
)
# Qt's generic hooks collect optional plugins and their dependencies.
# Keep only the native libraries used by the Windows viewer.
allowed = {"qt6core", "qt6gui", "qt6widgets", "qt6svg", "qt6network", "qt6opengl"}
def runtime_only(entry):
    name = Path(entry[0]).stem.lower()
    if name.startswith('qt6') and entry[0].lower().endswith('.dll'):
        return name in allowed
    return name not in {'qtvirtualkeyboardplugin', 'qpdf', 'qttest'}

a.binaries = [item for item in a.binaries if runtime_only(item)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name="注塑零件分析工具", debug=False, bootloader_ignore_signals=False,
          strip=False, upx=False, console=False, disable_windowed_traceback=False,
          icon=str(root / "src/ima/resources/icons/app.ico"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
               name="workbench")
