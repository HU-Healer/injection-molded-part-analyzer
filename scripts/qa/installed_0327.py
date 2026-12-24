import os
import sys
import time
import re
import ctypes
from pathlib import Path

import win32gui as gui
import win32api
import win32con
import win32process
from PIL import ImageGrab
from pywinauto import Desktop, keyboard, mouse

ROOT = Path(os.environ['RUNNER_TEMP']) / '注塑零件分析工具'
LINK = Path(os.environ['IMA_LINK'])
OUT = Path('artifacts/windows')
OUT.mkdir(parents=True, exist_ok=True)
WINDOWS = Desktop(backend="uia")


def wait_until(probe, seconds=35):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        value = probe()
        if value:
            return value
        time.sleep(.4)
    raise RuntimeError('Timeout ' + str(probe))


def app_window(pattern):
    items = []
    def found(hwnd, _):
        title = gui.GetWindowText(hwnd)
        if gui.IsWindowVisible(hwnd) and re.search(pattern, title):
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            p = win32api.OpenProcess(0x1000, False, pid)
            try:
                buf = ctypes.create_unicode_buffer(32768)
                n = ctypes.c_ulong(len(buf))
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(int(p), 0, buf, ctypes.byref(n)):
                    if Path(buf.value).parent in (ROOT, ROOT / 'workbench'):
                        items.append(hwnd)
            finally:
                p.Close()
    gui.EnumWindows(found, None)
    return items[0] if items else None


def capture(hwnd, name):
    rect = gui.GetWindowRect(hwnd)
    w, h = win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)
    if gui.GetForegroundWindow() != hwnd:
        gui.SetForegroundWindow(hwnd)
        time.sleep(.6)
    assert gui.GetForegroundWindow() == hwnd, 'app lost foreground'
    assert '注塑零件分析工具' in gui.GetWindowText(hwnd)
    frame = ImageGrab.grab(bbox=(max(0,rect[0]),max(0,rect[1]),min(w,rect[2]),min(h,rect[3])))
    frame.save(OUT / (name + '.png'))
    print('Captured', name, frame.size)
    return frame


def close(hwnd):
    gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0)
    wait_until(lambda: not gui.IsWindow(hwnd), 15)


def launch(path=None):
    os.startfile(str(LINK), 'open', arguments=('"'+str(path.resolve())+'"' if path else ''))
    title = r"注塑零件分析工具 0\.3\.27 .*" + (re.escape(path.stem) if path else '')
    hwnd = wait_until(lambda: app_window(title), 70)
    gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    gui.SetForegroundWindow(hwnd)
    time.sleep(1.4)
    print('Active',gui.GetWindowText(hwnd), gui.GetWindowRect(hwnd))
    return hwnd


def all_controls(hwnd):
    return WINDOWS.window(handle=hwnd).descendants()


def names(hwnd):
    return [c.window_text() for c in all_controls(hwnd) if c.is_visible()]


def control(hwnd, title, kind=None):
    return next((c for c in all_controls(hwnd) if c.is_visible() and title == c.window_text().replace('&','') and (kind is None or c.element_info.control_type == kind)),None)


def hit(hwnd, title):
    obj = wait_until(lambda: control(hwnd,title),8)
    box = obj.rectangle()
    print('Button', title,box)
    mouse.click(coords=(box.mid_point().x,box.mid_point().y))
    time.sleep(.8)


def inspect(hwnd):
    print('Controls', [(x.element_info.control_type, x.window_text()[:40]) for x in all_controls(hwnd) if x.is_visible() and x.window_text()][:65])


def rest():
    mouse.move(coords=(10, 15))
    time.sleep(.85)


def snap(hwnd,number):
    key=f'{number:02d}   '
    label=wait_until(lambda: next((c for c in all_controls(hwnd) if c.is_visible() and c.window_text().startswith(key)),None))
    point=label.rectangle().mid_point()
    mouse.click(coords=(point.x,point.y))
    wait_until(lambda:control(hwnd,'返回总览'))
    rest()
    capture(hwnd, f'focus{number}')
    hit(hwnd,'查看剖面')
    wait_until(lambda:control(hwnd,'返回卡扣'))
    rest()
    capture(hwnd, f'clip{number}')
    w,h = win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)
    x,y=w//2,h*3//5
    mouse.press(coords=(x,y))
    for i in range(12):
        mouse.move(coords=(x+11*i,y+6*i))
        time.sleep(.035)
    mouse.release(coords=(x+121,y+66))
    rest()
    capture(hwnd,f'turn{number}')
    hit(hwnd,'返回卡扣')
    hit(hwnd,'返回总览')


def main():
    print('Virtual screen',win32api.GetSystemMetrics(0),win32api.GetSystemMetrics(1))
    for name in ('shell','faulted'):
        path=Path('artifacts/fixtures/'+name+'.step')
        if not path.exists():
            continue
        hwnd=launch(path)
        hit(hwnd,'剖切')
        hit(hwnd,'反向剖切')
        hit(hwnd,'显示移动 / 旋转操纵器')
        hit(hwnd,'显示剖切平面')
        rest()
        capture(hwnd, name+'panel')
        hit(hwnd, '×')
        rest()
        capture(hwnd, name+'cut')
        close(hwnd)
    hwnd = launch(Path('artifacts/fixtures/ring.step'))
    hit(hwnd,'卡扣检查')
    wait_until(lambda:control(hwnd,'查看剖面'))
    rest()
    capture(hwnd,'snaps')
    for i in (8,10):
        snap(hwnd,i)
    close(hwnd)


if __name__ == '__main__':
    main()
