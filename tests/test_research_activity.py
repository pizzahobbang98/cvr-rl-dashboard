import os
import subprocess
from types import SimpleNamespace

from backend import lab_activity as activity


def test_no_pilot_mixing_and_snapshot_delay(tmp_path):
    def write(key, text):
        dest = tmp_path / (key+'.txt')
        dest.write_text(text, encoding='utf-8')
        os.utime(dest, (1000,1000))

    write('C_42', 'C_42 24/24 | 3900 전이/초 | 남은 시간 약 0.0분\n'
                  'C_42 32/64 | 3990 전이/초 | 남은 시간 약 0.5분\nC_42 64/64 |')
    write('C_43', 'C_43 24/24 | 3800 전이/초 | 남은 시간 약 0.0분\n')
    write('E_42', 'E_42 64/64 | 3820 전이/초 | 남은 시간 약 0.0분\n')
    (tmp_path/'eval_dev_0024_3').mkdir()
    result = activity.reward_progress(tmp_path, 1005)
    assert result['target'] == 64 and result['evaluations'] == []
    a,b,c = result['jobs'][:3]
    assert (a['step'],a['speed'],a['minutes']) == (32,3990,.5)
    assert b['state']=='waiting' and b['step']==0
    assert c['state']=='saving'
    (tmp_path/'E_42').mkdir()
    (tmp_path/'E_42/actor-0064.npz').write_bytes(b'test')
    suite = tmp_path/'eval_dev_0064_3'
    suite.mkdir()
    (suite/'manifest.json').write_text('{}')
    for f in ['C_42_anti_00','E_42_bad_01','F_42_super_00','E_42_bad_04']:
        (suite/(f+'.npz')).write_bytes(b'test')
    result = activity.reward_progress(tmp_path,1300)
    assert result['jobs'][0]['state']=='stale' and result['jobs'][0]['minutes'] is None
    assert result['jobs'][2]['state']=='saved'
    assert result['evaluations']==[dict(suite='dev',starts=3,count=2,total=72,summary=False)]


def test_training_tail_and_nonfinite(tmp_path):
    log = tmp_path/'progress.jsonl'
    log.write_text('{"steps":20,"seconds":10}\n{"steps":50,"seconds":20}\n{"steps":8')
    now = log.stat().st_mtime
    row = activity.model_progress(log,now,230)
    assert row['step']==50 and row['speed']==3 and row['minutes']==1
    assert activity.model_progress(log,now+600,230)['minutes'] is None
    log.write_text('{"steps":80,"seconds":30,"loss":NaN}\n')
    assert activity.model_progress(log,now,100).get('invalid')


def test_gpu_counters_and_failure(monkeypatch):
    monkeypatch.setattr(activity, '_GPU_CACHE', (float('-inf'),[]))
    monkeypatch.setattr(subprocess, 'run', lambda *a,**kw: SimpleNamespace(stdout="0, 52, 256, 4096\n"))
    assert activity.gpu_status()==[dict(index=0,load=52,used=256,total=4096)]
    monkeypatch.setattr(activity, '_GPU_CACHE', (float('-inf'),[]))
    def blocked(*args,**kwargs):
        raise subprocess.TimeoutExpired('nvidia-smi',2)
    monkeypatch.setattr(subprocess,'run',blocked)
    assert activity.gpu_status()==[]
