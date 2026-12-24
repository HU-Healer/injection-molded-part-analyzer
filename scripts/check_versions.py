"""Check every embedded release identifier before building or verifying."""
from pathlib import Path
import re
import tomllib


def check(root):
    version = tomllib.loads((root/'pyproject.toml').read_text('utf-8-sig'))['project']['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError(version)
    preview = version + '-preview'
    rules = [
        ('src/ima/__init__.py', r'__version__\s*=\s*"([^"]+)"', [version]),
        ('scripts/FileWindow.cs', r'Text = "注塑零件分析工具 (\S+) 预览版"', [version]),
        ('scripts/build.ps1', r"InjectionPartAnalyzer-([^']+)'", [preview, preview]),
        ('scripts/build.ps1', r"version='([^']+)'", [preview]),
        ('scripts/windows.iss', r'#define Ver "([^"]+)"', [preview]),
        ('scripts/windows.iss', r'AppVerName=\{#Product\} (\S+) 预览版', [version]),
        ('scripts/run.ps1', r'InjectionPartAnalyzer-([^\\]+)\\', [preview]),
        ('scripts/verify-package.ps1', r"InjectionPartAnalyzer-([^']+)'", [preview]),
        ('scripts/verify-package.ps1', r"build.version -ne '([^']+)'", [preview]),
    ]
    for name, pattern, expected in rules:
        found = re.findall(pattern, (root/name).read_text('utf-8-sig'))
        if found != expected:
            raise ValueError(f'{name} 版本不一致，实际 {found}，应为 {expected}')
    return preview


if __name__ == '__main__':
    print(check(Path(__file__).resolve().parents[1]))
