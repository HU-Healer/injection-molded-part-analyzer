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
        required = _winapi.OpenProcess(0x00100000, False, pid)
        handles.append(required)
        if _winapi.WaitForSingleObject(required, 0) != _winapi.WAIT_TIMEOUT:
            return False
        # A launcher can be inaccessible or already gone. Only GUI is required.
        try:
            launcher = os.getppid()
            if launcher and launcher != pid:
                extra = _winapi.OpenProcess(0x00100000, False, launcher)
                try:
                    if _winapi.WaitForSingleObject(extra, 0) == _winapi.WAIT_TIMEOUT:
                        handles.append(extra)
                finally:
                    if extra not in handles:
                        _winapi.CloseHandle(extra)
        except OSError:
            pass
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
