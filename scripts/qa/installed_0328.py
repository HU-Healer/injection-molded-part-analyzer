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

ROOT = Path(os.environ['LOCALAPPDATA']) / 'Programs' / '注塑零件分析工具'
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
    print('Captured', name, frame.size, flush=True)
    return frame


def close(hwnd):
    gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0)
    wait_until(lambda: not gui.IsWindow(hwnd), 15)


def launch(path=None, version='0.3.28'):
    os.startfile(str(LINK), 'open', arguments=('"'+str(path.resolve())+'"' if path else ''))
    title = re.escape("注塑零件分析工具 "+version) + " .*" + (re.escape(path.stem) if path else '')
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


def rest():
    mouse.move(coords=(10, 15))
    time.sleep(.85)


def cap_count(frame, open_panel=False):
    import numpy as np
    pix = np.array(frame)
    red, green, blue = pix[130:-65,340 if open_panel else 30:-30,:3].astype(int).transpose(2,0,1)
    mask = (red > 145) & (red-green > 20) & (green-blue > 25) & (blue < 150)
    return int(mask.sum())


def shell(name,version):
    hwnd = launch(Path(f'artifacts/fixtures/{name}.step'),version)
    assert control(hwnd,'剖切')
    hit(hwnd,'剖切')
    hit(hwnd,'反向剖切')
    hit(hwnd,'显示移动 / 旋转操纵器')
    hit(hwnd,'显示剖切平面')
    rest()
    base = 'old-' if version=='0.3.27' else ''
    capture(hwnd, base+name+'panel')
    if name == 'faulted' and version == '0.3.28':
        toggle = '对告警实体启用视图封口'
        check(hwnd,toggle,True)
        switch(hwnd,toggle,False)
        off = capture(hwnd, 'cap-off')
        switch(hwnd,toggle,True)
        on = capture(hwnd, 'cap-on')
        print('QA cap-off/on',cap_count(off,True),cap_count(on,True))
        assert cap_count(off,True) < 100 and cap_count(on,True)>1500, 'cap toggle ineffective'
    elif name == 'shell':
        assert not control(hwnd,'对告警实体启用视图封口')
    print('Panel',name,[x for x in names(hwnd) if '位置 ' in x])
    hit(hwnd,'×')
    rest()
    frame=capture(hwnd, base+name+'cut')
    total = cap_count(frame)
    print('Checked cap', name, version, total)
    close(hwnd)
    if version == '0.3.28':
        assert total > 600, (name, 'missing cap', total)
        if name == 'faulted':
            w,h = frame.size
            for x in (0,w//2):
                assert cap_count(frame.crop((x,0,x+w//2,h)))>850, 'side wall missing'
    else:
        assert total > 600, '0.3.27 baseline did not fill the closed section'
    return total


def save_and_check(hwnd,name,saved):
    import numpy as np
    # For equal pose and scale, every synthetic pair has the same local
    # profile. Exclude the toolbar, cube and labels from the drawing check.
    if saved:
        frame = capture(hwnd,name)
    else:
        frame = ImageGrab.grab(bbox=(0,0,1024,736))
    zone = np.array(frame.convert('RGB'))[215:675,20:850].astype(int)
    r,g,b=zone.transpose(2,0,1)
    cyan=(b>150)&(g>95)&(b-r>30)
    assert cyan.sum()>5000, (name,'missing section solids')
    # No assembly outlines may cross either of these empty margins.
    neutral = (r<110)&(g<110)&(b<110)
    empty = int(neutral[:,:145].sum()+neutral[175:,:305].sum())
    print('Checked section',name,'stray pixels',empty,'material',int(cyan.sum()))
    if empty>8:
        if not saved:
            capture(hwnd,name+'-failure')
        raise AssertionError((name,'stray wire',empty))


def snap(hwnd,number,repeat=False):
    key=f'{number:02d}   '
    label=wait_until(lambda: next((c for c in all_controls(hwnd) if c.is_visible() and c.window_text().startswith(key)),None), 10)
    point=label.rectangle().mid_point()
    mouse.click(coords=(point.x,point.y))
    wait_until(lambda:control(hwnd,'返回总览'),10)
    rest()
    saved=True
    suffix=str(number)+('-repeat' if repeat else '')
    if number in (8,10) and not repeat:
        capture(hwnd,'focus'+suffix)
    content='\n'.join(names(hwnd))
    for word in ['1.0000 mm', '4.0000 mm','0.1000 mm']:
        assert word in content, (number,word)
    hit(hwnd,'查看剖面')
    wait_until(lambda: control(hwnd,'返回卡扣'),15)
    rest()
    save_and_check(hwnd,'clip'+suffix,saved)
    x,y=510,453
    mouse.press(coords=(x,y))
    try:
        for i in range(12):
            mouse.move(coords=(x+11*i,y+6*i))
            time.sleep(.03)
    finally:
        mouse.release(coords=(x+121,y+66))
    rest()
    save_and_check(hwnd,'turn'+suffix,saved)
    hit(hwnd,'返回卡扣')
    hit(hwnd,'返回总览')
    rest()
    print('Checked snap',suffix,flush=True)


def check(hwnd,title,want):
    c = wait_until(lambda: control(hwnd,title),5)
    actual = c.get_toggle_state()
    print('QA checkbox',title,actual)
    assert actual == int(want), (title,want,actual)


def switch(hwnd,title,want):
    c = wait_until(lambda: control(hwnd,title),5)
    if c.get_toggle_state() != int(want):
        rect=c.rectangle()
        mouse.click(coords=(rect.left+10,rect.mid_point().y))
        rest()
    check(hwnd,title,want)


def appearance_panel(hwnd):
    hit(hwnd,'更多')
    # In the fixed 1024x768 test window the overflow menu starts with
    # explosion, properties and appearance.
    keyboard.send_keys('{HOME}{DOWN 3}{ENTER}',pause=.15)
    time.sleep(1.)
    if not control(hwnd,'透明表面'):
        print('QA menu',names(hwnd)[:25])
        capture(hwnd,'appearance-menu')
        raise AssertionError('Appearance panel missing')


def compare(frame1,frame2,desc):
    import numpy as np
    def sample(frame):
        return np.array(frame.convert('RGB'))[235:625,245:790].astype(int)
    a,b=sample(frame1),sample(frame2)
    different=int((np.abs(a-b).max(axis=2)>12).sum())
    print('QA appearance delta',desc,different,flush=True)
    return different


def appearance_check(hwnd):
    transparency='透明表面'
    edges='显示CAD边线（面边界 / 拓扑边）'
    rest()
    default=capture(hwnd,'normal')
    appearance_panel(hwnd)
    combos = [c for c in all_controls(hwnd) if c.is_visible() and c.element_info.control_type=='ComboBox']
    combos=[c for c in combos if c.rectangle().top>120]
    print('QA scope options',[(x.window_text(),str(x.rectangle())) for x in combos])
    if not combos:
        capture(hwnd,'appearance-menu')
        raise AssertionError('No scope selector')
    r=combos[-1].rectangle()
    mouse.click(coords=(r.mid_point().x,r.mid_point().y))
    time.sleep(.4)
    keyboard.send_keys('{END}{ENTER}',pause=.15)
    rest()
    switch(hwnd,transparency,True)
    switch(hwnd,edges,False)
    print('QA controls before', [n for n in names(hwnd) if '%' in n or '全部对象' in n])
    capture(hwnd,'style-before')
    hit(hwnd,'×')
    rest()
    edited=capture(hwnd,'model-before')
    assert compare(default,edited,'non-default style')>150, 'no visible style change'
    hit(hwnd,'卡扣检查')
    wait_until(lambda:control(hwnd,'查看剖面'))
    rest()
    before=capture(hwnd,'before')
    hit(hwnd,'查看剖面')
    wait_until(lambda:control(hwnd,'返回总览'))
    rest()
    save_and_check(hwnd,'direct',True)
    keyboard.send_keys('{ESC}')
    time.sleep(1.2)
    wait_until(lambda:control(hwnd,'查看剖面'),8)
    rest()
    after=capture(hwnd,'after')
    # Compare only the model, excluding navigation and independent labels.
    diff1=compare(before,after,'direct section Esc')
    hit(hwnd,'关闭检查')
    rest()
    back=capture(hwnd,'model-after')
    diff2=compare(edited,back,'close review')
    appearance_panel(hwnd)
    rest()
    capture(hwnd,'style-after')
    check(hwnd,transparency,True)
    check(hwnd,edges,False)
    print('QA controls after', [n for n in names(hwnd) if '%' in n or '全部对象' in n])
    assert diff1 < 200 and diff2 < 200, 'model appearance changed'
    print('PASS appearance after direct section and closing review')


def main():
    print('Virtual screen',win32api.GetSystemMetrics(0),win32api.GetSystemMetrics(1))
    assert os.getenv('RUNNER_ENVIRONMENT')=='github-hosted'
    if len(sys.argv)>1 and sys.argv[1]=='old':
        shell('faulted','0.3.27')
        return
    hwnd=launch()
    capture(hwnd,'home')
    close(hwnd)
    hwnd=launch(Path('artifacts/fixtures/ring.step'))
    try:
        appearance_check(hwnd)
    except Exception:
        if gui.GetForegroundWindow() == hwnd:
            capture(hwnd,'appearance-menu')
        raise
    close(hwnd)
    failures=[]
    for name in ('shell','faulted'):
        try:
            shell(name,'0.3.28')
        except AssertionError as e:
            print('Failed shell',str(e))
            failures.append(str(e))
    hwnd=launch(Path('artifacts/fixtures/ring.step'))
    hit(hwnd,'剖切')
    hit(hwnd,'外形尺寸')
    rest()
    capture(hwnd,'tools')
    hit(hwnd,'卡扣检查')
    wait_until(lambda: control(hwnd,'查看剖面'))
    rest()
    capture(hwnd,'snaps')
    assert len([n for n in names(hwnd) if re.match(r"^\d\d   ",n)])==10
    for n in (8,10,1,2,3,4,5,6,7,9):
        snap(hwnd,n)
    snap(hwnd,10,True)
    close(hwnd)
    assert not failures,failures
    print('PASS actual upgrade with both STEP sections, ten pairs, rotation, re-entry')


if __name__=='__main__':
    main()
