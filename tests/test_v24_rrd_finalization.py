from concurrent.futures import ThreadPoolExecutor
import time

from backend.rerun_compat import RrdReader
from backend.core import digest
from backend.robot import build_robot_rrd
from backend.recordings import build_rrd
from test_v21_replay_scene import spatial_fixture


def test_scene_files_are_finalized_before_becoming_visible(tmp_path):
    store, run = spatial_fixture(tmp_path)
    paths = [build_robot_rrd(store, run['id'], '0', '0'),
             build_rrd(store, run['id'], '0', '0', 'elevation', 'height', 'scene'),
             build_rrd(store, run['id'], '0', '0', 'elevation', 'height', 'points')]
    before = [(path.stat().st_size, digest(path)) for path in paths]
    for path in paths:
        reader = RrdReader(path)
        reader.store()  # This fails for a flush-only, unfinalized file.
        assert len(reader.recordings()) == 1 and reader.blueprints()
        assert list(reader.stream().to_chunks())
    time.sleep(.05)
    assert before == [(path.stat().st_size, digest(path)) for path in paths]
    assert not list((store.root/'rrd').glob('*.building.rrd'))


def test_simultaneous_sensor_requests_share_one_complete_file(tmp_path):
    store, run = spatial_fixture(tmp_path)
    def get():
        path = build_rrd(store, run['id'], '0', '0', 'elevation', 'height', 'scene')
        RrdReader(path).store()
        return path, digest(path)
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda _: get(), range(3)))
    assert results[0] == results[1] == results[2]
