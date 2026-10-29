"""Fetch only license text from pinned upstream projects; never execute it."""
from hashlib import sha256
from pathlib import Path
import json
from urllib.request import urlopen

root = Path(__file__).resolve().parents[1] / "third_party" / "licenses"
root.mkdir(parents=True, exist_ok=True)
sources = {
    "OCP-7.8.1.1-LICENSE.txt": "https://raw.githubusercontent.com/CadQuery/OCP/7.8.1.1/LICENSE",
    "OCCT-7.8.1-LGPL-2.1.txt": "https://raw.githubusercontent.com/Open-Cascade-SAS/OCCT/V7_8_1/LICENSE_LGPL_21.txt",
    "OCCT-7.8.1-EXCEPTION.txt": "https://raw.githubusercontent.com/Open-Cascade-SAS/OCCT/V7_8_1/OCCT_LGPL_EXCEPTION.txt",
    "VTK-9.3.1-Copyright.txt": "https://raw.githubusercontent.com/Kitware/VTK/v9.3.1/Copyright.txt",
    "Qt-6.8.3-LGPL-3.0.txt": "https://raw.githubusercontent.com/qt/qtbase/v6.8.3/LICENSES/LGPL-3.0-only.txt",
    "Qt-6.8.3-GPL-3.0.txt": "https://raw.githubusercontent.com/qt/qtbase/v6.8.3/LICENSES/GPL-3.0-only.txt",
    "PySide-6.8.3-LGPL-3.0.txt": "https://raw.githubusercontent.com/pyside/pyside-setup/v6.8.3/LICENSES/LGPL-3.0-only.txt",
}
records = []
for name, url in sources.items():
    data = urlopen(url, timeout=30).read()
    if len(data) < 200 or b"<html" in data[:200].lower():
        raise ValueError(f"Unexpected license response: {name}")
    (root / name).write_bytes(data)
    records.append({"file": name, "url": url, "sha256": sha256(data).hexdigest()})
    print(name, len(data), flush=True)
(root / "sources.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
