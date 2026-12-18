"""Simulate launcher state and subprocesses. No server or signal is actually used."""
import json
from types import SimpleNamespace
import pytest
import manage


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    folder=tmp_path/'dashboard'
    python=folder/'.venv/bin/python'
    page=folder/'frontend/dist/index.html'
    state=folder/'data/server.json'
    pid_dir=tmp_path/'proc/42'
    pid_dir.mkdir(parents=True)
    (pid_dir/'cwd').symlink_to(folder,target_is_directory=True)
    for file in (python,page,state):
        file.parent.mkdir(parents=True)
        file.touch()
    state.write_text(json.dumps(dict(pid=42,port=18766)))
    command=[str(python),'-m','backend.cli','serve','--port','18766']
    (pid_dir/'cmdline').write_bytes(('\0'.join(command)+'\0').encode())
    called=[]
    def stop(pid, sig):
        called.append(('stop',pid))
        (pid_dir/'cmdline').write_bytes(b'')
    def start(args, **kwargs):
        assert args==command
        assert kwargs['cwd']==folder
        called.append(('start',args[-1]))
        return SimpleNamespace(pid=43,poll=lambda:None)
    monkeypatch.setattr(manage,'ROOT',folder)
    monkeypatch.setattr(manage,'STATE',state)
    monkeypatch.setattr(manage,'PROC',tmp_path/'proc')
    monkeypatch.setattr(manage,'os',SimpleNamespace(kill=stop))
    monkeypatch.setattr(manage,'subprocess',SimpleNamespace(Popen=start))
    monkeypatch.setattr(manage,'health',lambda port:dict(pid=43))
    monkeypatch.setattr(manage.sys,'argv',['manage.py','restart','--port','18766'])
    monkeypatch.setattr(manage,'check_local_folders',lambda port:called.append(('browse',port)))
    return called,pid_dir,state


def test_restart_dashboard_only_and_stale_open(launcher,capsys):
    calls,proc,state=launcher
    manage.sys.argv[1]='start'
    manage.main()
    assert not calls and './research.sh restart' in capsys.readouterr().out
    manage.sys.argv[1]='restart'
    manage.main()
    assert calls==[('stop',42),('start','18766'),('browse',18766)]
    assert json.loads(state.read_text())==dict(pid=43,port=18766)


@pytest.mark.parametrize('case',['worker','collector','cwd','missing'])
def test_never_stop_unrelated_or_unready(launcher,case,tmp_path):
    calls,proc,state=launcher
    if case=='cwd':
        (proc/'cwd').unlink()
        (proc/'cwd').symlink_to(tmp_path,target_is_directory=True)
    elif case=='missing':
        (manage.ROOT/'frontend/dist/index.html').unlink()
    else:
        cmd=proc/'cmdline'
        cmd.write_bytes(cmd.read_bytes().replace(b'backend.cli',('backend.'+case).encode()))
    with pytest.raises(SystemExit,match='서버|프로세스'):
        manage.main()
    assert not calls and json.loads(state.read_text())['pid']==42


def test_restart_stale_state_does_not_signal(launcher):
    calls,proc,state=launcher
    (proc/'cmdline').unlink()
    manage.main()
    assert calls==[('start','18766'),('browse',18766)]
    assert json.loads(state.read_text())['pid']==43


@pytest.mark.parametrize('status,body,message',[
    (200, dict(folders=['synthetic'],places={'홈':'synthetic'}), '조회 성공'),
    (200, {}, '확인할 수 없습니다'),
    (405, {}, '확인 실패 (HTTP 405)'),
])
def test_restart_probe_uses_loopback_and_keeps_names_private(monkeypatch,capsys,status,body,message):
    import io
    class Connection:
        def __init__(self, host, port, timeout):
            assert host == '127.0.0.1' and port == 18766 and timeout > 0

        def request(self, method, url, payload, headers):
            assert method == 'POST' and url == '/api/local-folders'
            assert headers['Origin'] == 'http://127.0.0.1:18766' and headers['X-Model-Picker'] == '1'
            assert json.loads(payload) == {'purpose':'project'}

        def getresponse(self):
            response = io.BytesIO(json.dumps(body).encode())
            response.status = status
            return response

        def close(self):
            pass

    monkeypatch.setattr(manage.http.client,'HTTPConnection',Connection)
    manage.check_local_folders(18766)
    output = capsys.readouterr().out
    assert message in output and 'synthetic' not in output
