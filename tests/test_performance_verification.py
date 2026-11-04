import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_latency_distribution_reports_observed_tail():
    from ima.performance_verification import distribution
    assert distribution([]) == {'count': 0, 'max_ms': 0, 'p95_ms': 0}
    assert distribution(range(1, 101)) == {'count': 100, 'max_ms': 100, 'p95_ms': 96}


@pytest.mark.skipif(sys.platform != 'win32' or os.environ.get('IMA_VIEWER_VERIFICATION_TESTS') != '1',
                    reason='explicit source/frozen native performance QA protocol')
@pytest.mark.parametrize('tiny_hole', [False, True])
def test_source_native_performance_runs_cold_repeat_and_exact_confirmations(tmp_path, tiny_hole):
    from ima import __version__
    from ima.examples_viewer_034 import create_extended_input
    source = create_extended_input(tmp_path / 'inputs')
    if tiny_hole:
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        from tests.cad_fixtures import plate, write_step
        drill = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(5, 5, -1), gp_Dir(0, 0, 1)), .04, 4).Shape()
        source = write_step(BRepAlgoAPI_Cut(plate(), drill).Shape(), tmp_path / 'tiny-native-circle.step')
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / 'performance'
    environment = dict(os.environ, PYTHONPATH=str(root / 'src'))
    completed = subprocess.run([sys.executable, '-m', 'ima', '--verify-performance', str(source),
        '--verify-output', str(output)], cwd=root, env=environment, capture_output=True,
        text=True, encoding='utf-8', errors='replace', timeout=180)
    result = json.loads((output / 'performance-verification.json').read_text(encoding='utf-8'))
    assert completed.returncode == 0, result
    assert result['status'] == 'passed' and result['version'] == __version__
    assert [item['kind'] for item in result['imports']] == ['cold', 'session_repeat']
    assert result['imports'][1]['timings']['cache_reuse_hit'] == 1
    assert result['source_unchanged'] and result['source_faces_unchanged'] and result['project_unchanged']
    assert result['measurement_process_released'] and result['workers_released_before_exit']
    assert len(result['native_mouse_release']) >= 24
    assert result['queued_callbacks'] and result['heartbeat_20ms']['cold_import']['count'] > 0
    assert any(item['rotation_changed'] and item['zoom_changed'] for item in result['queued_rotation_zoom'])
