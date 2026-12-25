from pathlib import Path
import subprocess
import sys


def test_dependency_notices_copy_original_multiline_metadata(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "package_notices.py"
    (tmp_path / "注塑零件分析工具.exe").touch()
    result = subprocess.run([sys.executable, str(script), str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "licenses/upstream/sources.json").is_file()
    metadata = (tmp_path / "licenses/cadquery-ocp-novtk/METADATA.txt").read_text(encoding="utf-8")
    assert "cadquery-ocp-novtk" in metadata
    assert "Python wrapper" in metadata


def test_upgrade_recognizes_only_old_version_of_shared_libraries(tmp_path):
    from scripts.runtime_files import write_rules
    package = tmp_path / "package"
    internal = package / "workbench" / "_internal"
    internal.mkdir(parents=True)
    (internal / "libssl-3-x64.dll").touch()
    rules = tmp_path / "test.iss"
    write_rules(package, tmp_path, rules)
    deletes = rules.read_text("utf-8-sig").split("[Code]")[0]
    assert "libssl-3-x64.dll" not in deletes
    assert "libcrypto-3-x64.dll" in deletes and "Check: OldLibrary(" in deletes
    assert "*.dll" not in deletes
