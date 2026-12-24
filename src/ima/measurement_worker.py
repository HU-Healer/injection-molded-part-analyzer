"""Persistent native measurement process with file-only, flushed NDJSON IPC.

No GUI or stdin/stdout is used, including in a noconsole frozen application.
The parent kills this process to cancel a blocking native calculation.
"""
import json
from pathlib import Path
import re
import time

from ima.cad.measurement_choices import explicit_choice, smart_choices
from ima.cad.measurement_protocol import decode_picks, encode_choices, validate_tool_picks
from ima.ui.view_tools.measurement_catalog import TOOLS


_ID = re.compile(r'[0-9a-f]{32}')
_FILE = re.compile(r'([0-9a-f]{32})\.json')


def _identifier(value):
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise ValueError('测量任务或请求编号无效')
    return value


def compute_request(document, request, *, job_id, request_id=None):
    """Validate a complete catalog operation before invoking native services."""
    _identifier(job_id)
    if (not isinstance(request, dict)
            or set(request) != {'job_id', 'request_id', 'tool', 'reference', 'picks'}):
        raise ValueError('测量请求字段无效')
    if _identifier(request['job_id']) != job_id:
        raise ValueError('测量请求不属于当前任务')
    actual_id = _identifier(request['request_id'])
    if request_id is not None and actual_id != request_id:
        raise ValueError('测量请求编号与文件名不一致')
    tool, reference = request['tool'], request['reference']
    if not isinstance(tool, str) or tool not in TOOLS:
        raise ValueError('不支持的测量工具')
    picks = decode_picks(request['picks'])
    entry = validate_tool_picks(tool, reference, picks)
    return (smart_choices(document, entry.group, picks) if entry.smart else
            [explicit_choice(document, tool, picks, reference, entry.label)])


def run_server(init_json_path, parent_pid=None) -> int:
    import os
    if parent_pid is None:
        parent_pid = os.getppid()
    # Windows venv launchers can sit between the GUI and the interpreter.
    if not 0 < parent_pid <= 0xffffffff or parent_pid == os.getpid():
        return 2
    if os.name != 'nt':
        return _serve(init_json_path, lambda: os.getppid() == parent_pid)
    # Retain the original process object even if its PID is later reused.
    import _winapi
    try:
        handle = _winapi.OpenProcess(0x00100000, False, parent_pid)  # SYNCHRONIZE
    except OSError:
        return 2
    try:
        return _serve(init_json_path, lambda: _winapi.WaitForSingleObject(handle, 0) == 258)
    finally:
        _winapi.CloseHandle(handle)


def _serve(init_json_path, parent_alive) -> int:
    """Load one strict display cache and service atomic requests until killed."""
    try:
        init_path = Path(init_json_path).resolve(strict=True)
        init = json.loads(init_path.read_text(encoding='utf-8'))
        if (not isinstance(init, dict) or set(init) - {'preview_digest', 'source_digest'} != {'job_id', 'manifest_path'}
                or not isinstance(init['manifest_path'], str) or not init['manifest_path']):
            return 2
        job_id = _identifier(init['job_id'])
    except (ValueError, TypeError, KeyError, OSError):
        return 2
    directory = init_path.parent
    channel = directory / 'events.ndjson'
    with channel.open('w', encoding='utf-8', buffering=1) as stream:
        def send(kind, **data):
            stream.write(json.dumps({'job_id': job_id, 'type': kind, **data},
                                    ensure_ascii=True, allow_nan=False) + '\n')
            stream.flush()

        def error(exception, request_id=None):
            data = {'message': f'{type(exception).__name__}：{exception}'}
            if request_id is not None:
                data['request_id'] = request_id
            send('error', **data)

        try:
            from ima.cad.import_cache import load_display_cache
            requests = directory / 'requests'
            requests.mkdir(exist_ok=True)
            if requests.is_symlink() or requests.resolve().parent != directory:
                raise ValueError('测量请求目录无效')
            manifest = Path(init['manifest_path'])
            if not manifest.is_absolute():
                manifest = directory / manifest
            # Preview picks refer only to this session's identical decoded binary.
            digest = init.get('preview_digest')
            if init.get('source_digest') is not None:
                from ima.cad.measurement_source import reopen
                document = reopen(manifest, init['source_digest'])
            else:
                document = load_display_cache(manifest, preview=digest is not None, expected_digest=digest)
            send('ready')
        except Exception as exception:
            error(exception)
            return 1

        seen = set()
        while parent_alive():
            for path in sorted(requests.glob('*.json')):
                match = _FILE.fullmatch(path.name)
                if (match is None or path.name in seen or not path.is_file() or path.is_symlink()
                        or path.resolve().parent != requests.resolve()):
                    continue
                request_id = match.group(1)
                seen.add(path.name)
                try:
                    payload = json.loads(path.read_text(encoding='utf-8'))
                    choices = compute_request(document, payload, job_id=job_id, request_id=request_id)
                    send('result', request_id=request_id, choices=encode_choices(choices))
                except Exception as exception:
                    error(exception, request_id)
                finally:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass  # Keep the failed filename in seen until shutdown.
                    else:
                        seen.discard(path.name)
            time.sleep(.02)
        return 0
