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
    excludes=["tkinter", "matplotlib", "IPython", "PyQt5", "PyQt6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name="注塑零件分析工具", debug=False, bootloader_ignore_signals=False,
          strip=False, upx=False, console=False, disable_windowed_traceback=False,
          icon=str(root / "src/ima/resources/icons/app.ico"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
               name="InjectionPartAnalyzer-0.3.4-preview")
