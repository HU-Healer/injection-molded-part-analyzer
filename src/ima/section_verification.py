"""Local housing regression, in native viewport pixels."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest


def verify_sections(w, capture, result):
    import json
    import os
    from pathlib import Path
    cases = json.loads(Path(os.environ['IMA_SECTION_QA']).read_text(encoding='utf-8'))
    v, tools = w.viewport, w.view_tools
    def await_edges():
        for _ in range(500):
            if v.section_edges.actors:
                return
            QTest.qWait(30)
        raise AssertionError('截面边超时')
    panel = tools.overlay
    QTest.mouseClick(panel.buttons['section'], Qt.LeftButton)
    v.scene.configure_section(normal=(0,1,0), fraction=.765, reversed=True, show_gizmo=False, show_plane=False)
    QTest.mouseClick(panel.buttons['measure'], Qt.LeftButton)
    await_edges()
    v.standard_view((0,1,0))
    y = v.scene.snapshot()['plane_origin'][1]
    result['plane'] = y
    assert v.section_edges.actors
    capture('overview')
    for name, x, z, dx, dz, expected in cases:
        v.standard_view((0,1,0))
        v.view.SetScale(v.view.Scale()*3.6)
        v.view.SetAt(x,y,z)
        v.view.Redraw()
        QTest.qWait(250)
        for a,b in ((x,z),(x+dx,z+dz)):
            pos = QPoint(*v.view.Convert(a,y,b))/v.devicePixelRatioF()
            QTest.mouseMove(v, pos)
            QTest.qWait(100)
            QTest.mouseClick(v, Qt.LeftButton, pos=pos)
            QTest.qWait(160)
        QTest.mouseMove(panel.buttons['measure'])
        capture(name)
        result[name] = [[p.kind,p.point] for p in tools.pending]
        if tools.workflow.preview:
            result[name].append(tools.workflow.preview[0].value)
        assert all(p.kind == 'section' for p in tools.pending)
        assert len(result[name]) == 3 and abs(result[name][-1]-expected)<.0001, name
        assert all(0 < px < v.width()*v.devicePixelRatioF() and 0 < py < v.height()*v.devicePixelRatioF()
                   for px, py in (v.view.Convert(*pt) for pt in tools.workflow.preview[0].paths[0]))
        if name == 'wall':
            QTest.mouseClick(v, Qt.LeftButton, pos=QPoint(v.width()-200,v.height()-90))
            assert not tools.pending and not tools.annotations.labels
        elif name == 'rib':
            v.scene.configure_section(fraction=.75)
            await_edges()
            assert not tools.pending and not tools.annotations.labels and v.section_edges.actors
            v.scene.disable_section()
            assert not v.section_edges.actors
        else:
            tools.measurement.retry()
