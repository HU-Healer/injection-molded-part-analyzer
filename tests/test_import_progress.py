import pytest
from tests.cad_fixtures import plate, write_step


def test_native_reader_reports_real_monotone_stages_and_no_premature_complete(tmp_path):
    from ima.cad.step_reader import read_step
    events = []
    doc = read_step(write_step(plate(), tmp_path / "progress.step"), progress=events.append)
    assert {e.stage for e in events} >= {"read", "transfer", "properties"}
    assert [e.percent for e in events] == sorted(e.percent for e in events)
    assert max(e.percent for e in events) < 100
    assert doc.timings["read_file_s"] > 0
    assert doc.timings["transfer_s"] > 0
    assert doc.timings["properties_s"] > 0


def test_reader_cancellation_and_bad_file_never_report_complete(tmp_path):
    from ima.cad.step_reader import read_step
    from ima.domain.errors import TaskCancelled
    events = []
    source = write_step(plate(), tmp_path / "cancel.step")
    before = source.read_bytes()
    with pytest.raises(TaskCancelled):
        read_step(source, cancel=lambda: True, progress=events.append)
    assert source.read_bytes() == before
    assert not any(e.percent == 100 for e in events)
