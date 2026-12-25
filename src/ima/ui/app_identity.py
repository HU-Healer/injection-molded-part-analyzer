"""One application identity for source, frozen Qt windows and the taskbar."""
import ctypes
from functools import lru_cache
from pathlib import Path
import sys

from PySide6.QtGui import QIcon
from PySide6.QtCore import QSettings

ORGANIZATION = 'Healer'
APPLICATION = 'InjectionPartAnalyzer'


def app_settings():
    current = QSettings(ORGANIZATION, APPLICATION)
    flag = 'migration/legacySettings1'
    if not current.contains(flag):
        for vendor, product, names in (
            ('HU-Healer', APPLICATION, ('hideKey', 'showKey')),
            (APPLICATION, 'MaterialLibrary', ('grades',)),
        ):
            legacy = QSettings(vendor, product)
            legacy.setFallbacksEnabled(False)
            for key in names:
                if not current.contains(key) and legacy.contains(key):
                    current.setValue(key, legacy.value(key))
        current.sync()
        if current.status() == QSettings.NoError:
            current.setValue(flag, True)
            current.sync()
    return current


WINDOWS_APP_ID = 'HU-Healer.InjectionPartAnalyzer'


def resource_directory():
    # PyInstaller preserves this package-relative layout under _internal.
    return Path(__file__).resolve().parents[1] / 'resources' / 'icons'


@lru_cache(maxsize=1)
def application_icon():
    path = resource_directory() / 'app.ico'
    icon = QIcon(str(path))
    if not path.is_file() or icon.isNull():
        raise RuntimeError('应用图标资源缺失，请保留完整程序目录')
    return icon


def configure_application(app):
    if sys.platform == 'win32':
        method = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        method.argtypes = [ctypes.c_wchar_p]
        method.restype = ctypes.c_long
        result = method(WINDOWS_APP_ID)
        if result < 0:
            raise OSError(f'Windows任务栏应用身份设置失败：HRESULT {result:#x}')
    app.setOrganizationName(ORGANIZATION)
    app.setApplicationName(APPLICATION)
    app.setApplicationDisplayName('注塑零件分析工具')
    app.setWindowIcon(application_icon())
