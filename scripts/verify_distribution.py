"""Verify the frozen archive and the shipped native library inventory."""
import hashlib
import json
from pathlib import Path
import sys

from PyInstaller.archive.readers import CArchiveReader


root = Path(sys.argv[1])
work = root / 'workbench'
archive = CArchiveReader(str(work / '注塑零件分析工具.exe'))
modules = archive.open_embedded_archive('PYZ.pyz').toc
unexpected = [name for name in modules if
              name.split('.')[0] in {'PIL', 'matplotlib', 'pytest'}
              or name == 'ima.smoke' or (name.startswith('ima.') and 'verification' in name)]
if unexpected:
    raise ValueError(unexpected)
if b'PerMonitorV2' not in (root / '注塑零件分析工具.exe').read_bytes():
    raise ValueError('Missing DPI manifest')
licenses = root / 'licenses'
inventory = (licenses / 'BINARIES.sha256').read_text(encoding='utf8').splitlines()
actual = [f'{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(root)}'
          for f in [root/'注塑零件分析工具.exe', *sorted(work.rglob('*'))] if f.suffix.lower() in ('.pyd', '.dll', '.exe')]
if inventory != actual:
    raise ValueError('Native file inventory mismatch')
for entry in json.loads((licenses/'upstream/sources.json').read_text(encoding='utf8')):
    path = licenses/'upstream'/entry['file']
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
        raise ValueError(path)
print(len(actual), 'native files verified')
