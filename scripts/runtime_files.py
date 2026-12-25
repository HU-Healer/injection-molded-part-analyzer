"""Build an explicit Inno allowlist from the pinned wheel and final distribution."""
import hashlib
from pathlib import Path
import re
import sys


def omit_qt(rel):
    """Only optional wheel assets that are unused by the Windows CAD app."""
    path = rel.as_posix().lower()
    if path.startswith('pyside6/translations/') and path.endswith('.qm'):
        return not path.endswith(('_zh_cn.qm', '_zh_tw.qm', '_en.qm'))
    if path.startswith('pyside6/plugins/'):
        return rel.name.lower() in {
            'qtuiotouchplugin.dll', 'qdirect2d.dll', 'qminimal.dll',
            'qnetworklistmanager.dll', 'qcertonlybackend.dll', 'qopensslbackend.dll',
            'qschannelbackend.dll', 'qicns.dll', 'qtga.dll', 'qtiff.dll', 'qwbmp.dll',
            'qwebp.dll', 'qgif.dll',
        }
    return path in {'pyside6/qt6network.dll', 'pyside6/qtnetwork.pyd', 'pyside6/qt6opengl.dll'}


def write_rules(package, site, output):
    internal = package / 'workbench' / '_internal'
    rules = ['[InstallDelete]']
    # Only known wheel bytes, never a wildcard deletion or a user-modified file.
    for pattern in ('vtk.libs/*.dll', 'vtkmodules/*.pyd'):
        for path in sorted(site.glob(pattern)):
            rel = path.relative_to(site)
            if (internal / rel).exists():
                continue
            if not re.fullmatch(r'[\w.-]+', path.name):
                raise ValueError(path)
            target = str(Path(r'workbench\_internal') / rel)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            rules.append(f"""Type: files; Name: "{{app}}\\{target}"; Check: OldLibrary('{target}', '{digest}')""")
    # Use the locked Qt wheel as reference. Local modifications are retained.
    for path in sorted((site / 'PySide6').rglob('*')):
        rel = path.relative_to(site)
        if not omit_qt(rel) or (internal / rel).exists() or not path.is_file():
            continue
        if not all(re.fullmatch(r'[\w.-]+', part) for part in rel.parts):
            raise ValueError(rel)
        target = str(Path(r'workbench\_internal') / rel)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        rules.append(fr"""Type: files; Name: "{{app}}\{target}"; Check: OldLibrary('{target}', '{digest}')""")
    # Pinned hashes from the last full (VTK) distribution. Never remove
    # a user replacement or a file present in the new package.
    for line in Path(__file__).with_name('legacy-0328.sha256').read_text('utf8').splitlines():
        digest, name = line.split('  ', 1)
        if not re.fullmatch(r'[a-f0-9]{64}', digest) or not re.fullmatch(
                r'workbench\\_internal\\(?:(?:cadquery_ocp|vtk)\.libs\\[\w.-]+|PySide6\\opengl32sw|lib(?:crypto|ssl)-3-x64)\.dll', name):
            raise ValueError(name)
        if not (package / name.replace('\\', '/')).exists():
            rules.append(fr"""Type: files; Name: "{{app}}\{name}"; Check: OldLibrary('{name}', '{digest}')""")
    for dirname in ('vtkmodules', 'vtk.libs', 'cadquery_ocp.libs'):
        rules.append(fr'Type: dirifempty; Name: "{{app}}\workbench\_internal\{dirname}"; Check: IsExistingWorkbench')
    rules += ['[Code]', 'procedure CompactRuntime;', 'begin']
    batch = ''
    for path in sorted(internal.rglob('*')):
        if path.suffix.lower() not in ('.dll', '.pyd', '.qm', '.zip') or path.stat().st_size < 16384:
            continue
        rel = str(path.relative_to(internal))
        if any(char in rel for char in "'{}*?"):
            raise ValueError(path)
        arg = f' "{rel}"'
        if len(batch) + len(arg) > 1500:
            rules.append(f"  CompressLibraries('{batch}');")
            batch = ''
        batch += arg
    if batch:
        rules.append(f"  CompressLibraries('{batch}');")
    rules.append('end;')
    output.write_text('\n'.join(rules) + '\n', encoding='utf-8-sig')


if __name__ == '__main__':
    write_rules(Path(sys.argv[1]), Path(sys.prefix) / 'Lib/site-packages',
                Path(__file__).resolve().parents[1] / 'build' / 'runtime-files.iss')
