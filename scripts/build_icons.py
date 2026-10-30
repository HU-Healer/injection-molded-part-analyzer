"""Reproduce Windows/Qt icons from the user's selected, unmodified source.

Qt scales premultiplied RGBA to retain clean transparent edges. The ICO is a
standard ICONDIR containing complete PNG images (Windows Vista and later).
No drawing, cropping, palette substitution, or new generated artwork is used.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'docs/assets/icons/proposals-v2/A-folded-m.png'
SOURCE_SHA256 = '03aecadef6c3ecb7ba2258a7b2b3cffe32ffacaed409458ebf52476a0056e470'
SIZES = (16, 24, 32, 48, 64, 128, 256)


def build(output: Path):
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError('Selected icon source changed; review the source before generating')
    image = QImage(str(SOURCE)).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if image.isNull() or image.width() != image.height() or not image.hasAlphaChannel():
        raise ValueError('Selected icon must be a square RGBA image')
    output.mkdir(parents=True, exist_ok=True)
    payloads = []
    hashes = {}
    for size in SIZES:
        path = output / f'app-{size}.png'
        scaled = image.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        if not scaled.save(str(path), 'PNG'):
            raise OSError(f'Cannot write icon size {size}')
        data = path.read_bytes()
        payloads.append(data)
        hashes[path.name] = hashlib.sha256(data).hexdigest()
    offset = 6 + 16 * len(SIZES)
    entries = []
    for size, data in zip(SIZES, payloads):
        entries.append(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    icon_data = struct.pack('<HHH', 0, 1, len(SIZES)) + b''.join(entries) + b''.join(payloads)
    (output / 'app.ico').write_bytes(icon_data)
    hashes['app.ico'] = hashlib.sha256(icon_data).hexdigest()
    manifest = {
        'source': SOURCE.relative_to(ROOT).as_posix(), 'source_sha256': SOURCE_SHA256,
        'generator': 'scripts/build_icons.py', 'sizes': SIZES,
        'filter': 'Qt 6 SmoothTransformation, premultiplied RGBA', 'sha256': hashes,
    }
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'src/ima/resources/icons')
    args = parser.parse_args()
    build(args.output_dir)
    print('Generated 7 PNG sizes and multi-resolution ICO from selected A source')
