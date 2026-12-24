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
        ('scripts/FileWindow.cs', r'Text = "注塑零件分析工具 " \+ (.+) \+ " 预览版";',
         ['System.Reflection.Assembly.GetExecutingAssembly().GetName().Version.ToString(3)']),
        ('scripts/build.ps1', r"InjectionPartAnalyzer-([^']+)'", [preview, preview]),
        ('scripts/build.ps1', r"version='([^']+)'", [preview]),
        ('scripts/windows.iss', r'#define ReleaseVersion "([^"]+)"', [version]),
        ('scripts/windows.iss', r'#define Ver ReleaseVersion \+ "([^"]+)"', ['-preview']),
        ('scripts/windows.iss', r'AppVerName=\{#Product\} (\S+) 预览版', ['{#ReleaseVersion}']),
        ('scripts/run.ps1', r'InjectionPartAnalyzer-([^\\]+)\\', [preview]),
        ('scripts/verify-package.ps1', r"InjectionPartAnalyzer-([^']+)'", [preview]),
        ('scripts/verify-package.ps1', r"build.version -ne '([^']+)'", [preview]),
    ]
    for name, pattern, expected in rules:
        found = re.findall(pattern, (root/name).read_text('utf-8-sig'))
        if found != expected:
            raise ValueError(f'{name} 版本不一致，实际 {found}，应为 {expected}')
    # Protect both app entry points when repairing a build with the same file version.
    installer = (root/'scripts/windows.iss').read_text('utf-8-sig')
    for entry in (r'{#Package}\{#Product}.exe', r'{#Package}\workbench\{#Product}.exe'):
        lines = [s for s in installer.splitlines() if s.startswith(f'Source: "{entry}";')]
        if len(lines) != 1 or 'Flags: ignoreversion; AfterInstall: VerifyInstalledVersion' not in lines[0]:
            raise ValueError(f'windows.iss 缺少覆盖和安装校验 {entry}')
    if 'Path := ExpandConstant(CurrentFileName);' not in installer:
        raise ValueError('windows.iss 需要展开安装文件的目标路径')
    runtime = [s for s in installer.splitlines() if s.startswith(r'Source: "{#Package}\workbench\*";')]
    if (len(runtime) != 1 or r'DestDir: "{app}\workbench";' not in runtime[0]
            or 'Flags: ignoreversion recursesubdirs createallsubdirs' not in runtime[0]):
        raise ValueError('windows.iss 工作台私有运行库必须随安装包完整更新')
    return preview


if __name__ == '__main__':
    print(check(Path(__file__).resolve().parents[1]))
