"""Reuse only a live session's previously accepted raw STEP transport.

The expected manifest digest comes from successful strict parent decoding.
No persistent cache catalog or editable Project statistics establish trust.
Source bytes, reader/application versions and every binary are checked again;
the ordinary receiving decoder still validates the full native face identity.
"""
import hashlib
import json
from pathlib import Path
import re
import time

from ima import __version__
from ima.cad.import_progress import ImportProgress
from ima.cad.step_reader import geometry_version


_FORMAT = 'ima-session-import-1'


def _context():
    return {'format': _FORMAT, 'kind': 'step', 'application_version': __version__,
            'geometry_version': geometry_version()}


def _publish(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    temporary.replace(path)


def stamp_step_cache(manifest):
    path = Path(manifest)
    data = json.loads(path.read_text(encoding='utf-8'))
    data['session_import'] = _context()
    _publish(path, data)


def cache_hint(document):
    path = getattr(document, '_runtime_manifest_path', None)
    digest = getattr(document, '_runtime_manifest_sha256', None)
    if path is None or not isinstance(digest, str):
        return None
    return {'manifest_path': str(path), 'manifest_sha256': digest}


def reuse_step_cache(source, hint, directory, *, progress=None, preview=False):
    """Return False on a cache miss; never publish an unchecked manifest."""
    started = time.perf_counter()
    try:
        if (not isinstance(hint, dict) or set(hint) != {'manifest_path', 'manifest_sha256'}
                or not isinstance(hint['manifest_path'], str)
                or not isinstance(hint['manifest_sha256'], str)
                or re.fullmatch('[0-9a-f]{64}', hint['manifest_sha256']) is None):
            return False
        manifest = Path(hint['manifest_path'])
        if not manifest.is_absolute() or manifest.is_symlink():
            return False
        raw = manifest.read_bytes()
        if hashlib.sha256(raw).hexdigest() != hint['manifest_sha256']:
            return False
        data = json.loads(raw.decode('utf-8'))
        project = data['project']
        from ima.cad.import_cache import FULL_FORMAT, PREVIEW_FORMAT
        if (data['format'] != (PREVIEW_FORMAT if preview else FULL_FORMAT) or data.get('session_import') != _context()
                or project['geometry_version'] != geometry_version()
                or len(data['items']) != len(project['bodies']) or not data['items']):
            return False
        source = Path(source).resolve()
        source_state = source.stat()
        source_stamp = (source_state.st_size, source_state.st_mtime_ns, source_state.st_ino, source_state.st_dev)
        size = source_state.st_size
        if not 0 < size <= 512 * 1024 * 1024:
            return False
        hasher = hashlib.sha256()
        phase = time.perf_counter()
        with source.open('rb') as stream:
            count = 0
            while block := stream.read(1024 * 1024):
                hasher.update(block)
                count += len(block)
                if count > size:
                    return False
                if progress:
                    progress(ImportProgress('read', int(5 * count / size), '读取源文件与校验', count, size))
        source_read_s = time.perf_counter() - phase
        if hasher.hexdigest() != project['source_sha256']:
            return False
        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        phase = time.perf_counter()
        for index, (item, body) in enumerate(zip(data['items'], project['bodies'])):
            name = f'body-{index:05}.bin'
            if item['file'] != name or item['body_id'] != body['id']:
                return False
            binary = manifest.parent / name
            if binary.is_symlink():
                return False
            temporary = target / (name + '.tmp')
            check = hashlib.sha256()
            with binary.open('rb') as stream, temporary.open('wb') as output:
                while block := stream.read(1024 * 1024):
                    check.update(block)
                    output.write(block)
            if check.hexdigest() != item['sha256']:
                temporary.unlink()
                return False
            temporary.replace(target / name)
            if progress:
                progress(ImportProgress('read', 5, '核对本次会话几何准备', index + 1, len(data['items'])))
        current = source.stat()
        if source_stamp != (current.st_size, current.st_mtime_ns, current.st_ino, current.st_dev):
            return False
        project['source_path'], project['source_name'] = str(source), source.name
        # Durations describe this invocation; old cold work is never reported
        # as newly executed work. Triangle count describes prepared geometry.
        old_timings = data.get('timings', {})
        data['timings'] = {name: 0.0 for name in ('read_file_s', 'transfer_s', 'properties_s',
            'fingerprints_s', 'enumeration_s', 'mesh_s', 'draft_candidates_s', 'cache_write_s')}
        data['timings'].update(source_read_s=source_read_s, cache_reuse_hit=1,
            cache_reuse_copy_s=time.perf_counter() - phase,
            cache_reuse_total_s=time.perf_counter() - started,
            triangles=old_timings.get('triangles', 0))
        _publish(target / 'manifest.json', data)
        if progress:
            progress(ImportProgress('cache', 88, '源文件未变，复用本次会话已验收的几何准备',
                                    len(data['items']), len(data['items'])))
        return True
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return False
