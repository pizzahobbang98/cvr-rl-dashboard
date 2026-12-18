#!/usr/bin/env python3
"""Start/stop only this local application. Never manages training/robot processes."""
import argparse
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT=Path(__file__).resolve().parent
STATE=ROOT/'data'/'server.json'
PROC=Path('/proc')


def owned(state):
    try:
        pid=int(state['pid'])
        if pid<=1:return False
        proc=PROC/str(pid)
        args=(proc/'cmdline').read_bytes().decode().rstrip('\0').split('\0')
        return (args==[str(ROOT/'.venv/bin/python'),'-m','backend.cli','serve','--port',str(state['port'])]
                and (proc/'cwd').resolve(strict=True)==ROOT)
    except (OSError,KeyError,TypeError,ValueError):return False


def health(port):
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health',timeout=1) as response:
        return json.load(response)


def check_local_folders(port):
    """Probe the running process after restart. Never print directory names."""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=4)
    try:
        conn.request('POST', '/api/local-folders', json.dumps({'purpose':'project'}),
                     {'Content-Type':'application/json', 'X-Model-Picker':'1',
                      'Origin':f'http://127.0.0.1:{port}'})
        response = conn.getresponse()
        if response.status != 200:
            print(f'홈 폴더 확인 실패 (HTTP {response.status})')
            return
        body = json.load(response)
        if isinstance(body, dict) and isinstance(body.get('folders'), list) and '홈' in body.get('places', {}):
            print('홈 폴더 목록 조회 성공')
        else:
            print('홈 폴더 목록을 확인할 수 없습니다. 서버 버전을 확인하세요.')
    except (http.client.HTTPException, OSError, ValueError):
        print('홈 폴더 확인 실패 · 서버 응답을 읽을 수 없습니다.')
    finally:
        conn.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['start','stop','restart','status']);parser.add_argument('--port',type=int,default=8765);parser.add_argument('--open',action='store_true');args=parser.parse_args()
    state=json.loads(STATE.read_text()) if STATE.is_file() else {}
    running=owned(state)
    if args.command=='status':
        if running:print(f'실행 중: http://127.0.0.1:{state["port"]}')
        elif state:print('서버 기록이 있으나 현재 세션에서 실행 여부를 확인할 수 없습니다.')
        else:print('중지됨')
        return
    python=ROOT/'.venv/bin/python';index=ROOT/'frontend/dist/index.html'
    if args.command=='restart' and (not python.exists() or not index.exists()):
        raise SystemExit('대시보드 설치와 화면 빌드를 먼저 확인하세요. 서버를 유지합니다.')
    if args.command in ('stop','restart'):
        if running:
            if args.command=='restart':
                args.port=state['port']
            os.kill(int(state['pid']),signal.SIGTERM)
            for _ in range(100):
                if not owned(state):break
                time.sleep(.05)
            if owned(state):raise SystemExit('서버가 아직 종료 중입니다. 잠시 후 상태를 확인하세요.')
            print('CVR Lab-RL DashBoard 서버를 종료했습니다.')
            STATE.unlink(missing_ok=True)
        elif state and (PROC/str(state.get('pid'))/'cmdline').exists():
            raise SystemExit('실행 중인 프로세스가 이 폴더의 대시보드인지 확인할 수 없습니다. 변경하지 않았습니다.')
        if args.command=='stop':return
        running=False
    if not running:
        if not python.exists() or not index.exists():raise SystemExit('먼저 README의 설치·빌드 절차를 완료하세요.')
        STATE.parent.mkdir(exist_ok=True)
        with (STATE.parent/'server.log').open('ab') as logfile:
            proc=subprocess.Popen([str(python),'-m','backend.cli','serve','--port',str(args.port)],cwd=ROOT,stdout=logfile,stderr=logfile,start_new_session=True)
        state={'pid':proc.pid,'port':args.port}
        for _ in range(80):
            if proc.poll() is not None:raise SystemExit('서버 시작 실패: data/server.log를 확인하세요.')
            try:
                if health(args.port).get('pid')==proc.pid:break
            except (OSError, ValueError):pass
            time.sleep(.1)
        else:raise SystemExit('서버 준비 시간 초과: data/server.log를 확인하세요.')
        STATE.write_text(json.dumps(state))
        if args.command == 'restart':
            check_local_folders(args.port)
    else:
        try:
            if not health(state['port']).get('local_folders'):
                print('이전 대시보드 서버가 실행 중입니다. 폴더 찾기를 쓰려면 ./research.sh restart 를 실행하세요.')
        except (OSError, ValueError):
            print('대시보드 응답을 확인할 수 없습니다. data/server.log를 확인하세요.')
    url=f'http://127.0.0.1:{state["port"]}'
    print(url)
    if args.open:webbrowser.open(url)


if __name__=='__main__':main()
