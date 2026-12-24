"""Guard against packaged homepage/workbench version drift."""
from pathlib import Path
import shutil

import pytest

from scripts.check_versions import check


@pytest.mark.parametrize('file,old,new', [
    ('FileWindow.cs', 'System.Reflection.Assembly.GetExecutingAssembly().GetName().Version.ToString(3)', '"0.0.0"'),
    ('windows.iss', 'Flags: ignoreversion; AfterInstall: VerifyInstalledVersion', ''),
    ('windows.iss', r'workbench\{#Product}.exe"; DestDir: "{app}\workbench"; Flags: ignoreversion',
     r'workbench\{#Product}.exe"; DestDir: "{app}\workbench"; Flags: onlyifdoesntexist'),
    ('windows.iss', 'ignoreversion recursesubdirs createallsubdirs', 'recursesubdirs createallsubdirs'),
    ('windows.iss', 'ExpandConstant(CurrentFileName)', 'CurrentFileName'),
    ('windows.iss', '{#ReleaseVersion} 预览版', '0.0.0 预览版'),
])
def test_reject_stale_home_or_skipped_upgrade(tmp_path, file, old, new):
    root = Path(__file__).resolve().parents[1]
    for name in ('pyproject.toml', 'src/ima/__init__.py', 'scripts/build.ps1',
                 'scripts/windows.iss', 'scripts/FileWindow.cs', 'scripts/run.ps1',
                 'scripts/verify-package.ps1'):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, tmp_path / name)
    assert check(tmp_path) == check(root)
    path = tmp_path / 'scripts' / file
    text = path.read_text(encoding='utf-8-sig')
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding='utf-8')
    with pytest.raises(ValueError, match=file):
        check(tmp_path)
