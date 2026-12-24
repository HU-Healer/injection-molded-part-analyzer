"""Collect shipped dependency notices from the exact local distributions."""
from importlib.metadata import distribution
from pathlib import Path
import shutil
import sys
import json
import hashlib

destination = Path(sys.argv[1]) / "licenses"
destination.mkdir(parents=True, exist_ok=True)
vendored = Path(__file__).resolve().parents[1] / "third_party" / "licenses"
if not vendored.is_dir() or not (vendored / "sources.json").is_file():
    raise ValueError("缺少已锁定的第三方许可文本，请先运行 scripts/fetch_notices.py")
for record in json.loads((vendored/'sources.json').read_text(encoding='utf8')):
    if hashlib.sha256((vendored/record['file']).read_bytes()).hexdigest() != record['sha256']:
        raise ValueError('上游许可文本校验失败 ' + record['file'])
shutil.copytree(vendored, destination / "upstream", dirs_exist_ok=True)
shutil.copy2(vendored.parents[1]/'第三方许可说明.md', destination.parent)
packages = ["cadquery-ocp", "vtk", "PySide6", "PySide6-Essentials", "shiboken6", "numpy", "pyinstaller"]
records = []
for package in packages:
    dist = distribution(package)
    records.append(f"{package} {dist.version}: {dist.metadata.get('License', '见原始许可文件')}\n项目：{dist.metadata.get('Home-page', '')}")
    folder = destination / package
    folder.mkdir(exist_ok=True)
    for file in dist.files or []:
        if any(word in str(file).upper() for word in ("LICENSE", "COPYING", "NOTICE", "COPYRIGHT")):
            source = Path(dist.locate_file(file))
            if source.is_file():
                target = folder / str(file).replace("/", "_").replace("\\", "_")
                shutil.copy2(source, target)
    # Preserve the original metadata text. Serializing email.Message can reject
    # older wheels' multiline Description headers on patched Python versions.
    (folder / "METADATA.txt").write_text(dist.read_text("METADATA") or "", encoding="utf-8", newline="\n")
python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.exists():
    shutil.copy2(python_license, destination / "Python-LICENSE.txt")
(destination / "DEPENDENCIES.txt").write_text("\n\n".join(records), encoding="utf-8")
files = [destination.parent/'注塑零件分析工具.exe', *sorted((destination.parent/'workbench').rglob('*'))]
inventory = [f'{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(destination.parent)}'
             for f in files if f.suffix.lower() in ('.pyd', '.dll', '.exe')]
(destination/'BINARIES.sha256').write_text('\n'.join(inventory), encoding='utf8')
