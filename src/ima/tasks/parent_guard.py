"""Windows worker-only guard. Start before importing CAD or Qt modules."""
import os
from threading import Thread


def watch_parent(pid):
    if os.name != 'nt':
        return os.getppid() == pid
    if not 0 < pid <= 0xffffffff or pid == os.getpid():
        return False
    import _winapi
    handles = []
    try:
        # The venv launcher may be the immediate parent. Its termination
        # on explicit cancel must also stop the actual CAD interpreter.
        for owner in {pid, os.getppid()}:
            handle = _winapi.OpenProcess(0x00100000, False, owner)
            handles.append(handle)
            if _winapi.WaitForSingleObject(handle, 0) != _winapi.WAIT_TIMEOUT:
                return False
        Thread(target=_wait_for_exit, args=(tuple(handles),),
               name='worker-parent', daemon=True).start()
        handles.clear()  # The wait thread owns them for this worker lifetime.
        return True
    except OSError:
        return False
    finally:
        for handle in handles:
            _winapi.CloseHandle(handle)


def _wait_for_exit(handles):
    import _winapi
    # Independent of the request polling interval. Only this isolated worker
    # exits, even when an import or measurement is in progress.
    _winapi.WaitForMultipleObjects(handles, False, _winapi.INFINITE)
    # Skip DLL detach only on unexpected owner loss; normal worker completion
    # still unwinds through the interpreter.
    _winapi.TerminateProcess(_winapi.GetCurrentProcess(), 0)
