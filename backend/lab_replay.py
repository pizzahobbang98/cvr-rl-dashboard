"""Link local constant-rate clips to exact, immutable evaluation records."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from fractions import Fraction
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .core import DATA, Store, digest, dumps
from .media_validation import validate_media
from .research import fingerprint, init, one, project_row, trial_context, trials


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True,allow_inf_nan=False,str_strip_whitespace=True)


class Signal(Strict):
    name: str = Field(min_length=1,max_length=60)
    unit: str = Field(min_length=1,max_length=20)
    values: list[float] = Field(min_length=2,max_length=30000)


class Clip(Strict):
    trial: str
    seed: int | None
    condition: str
    case: int
    episode_sha256: str = Field(pattern='^[a-f0-9]{64}$')
    file: str = Field(pattern=r'^[^/\\]+\.(mp4|webm)$',max_length=200)
    sha256: str = Field(pattern='^[a-f0-9]{64}$')
    fps: float = Field(gt=0,le=240)
    duration: float = Field(gt=0,le=3600)
    start_time: float = Field(ge=0)
    times: list[float] = Field(min_length=2,max_length=30000)
    signals: list[Signal] = Field(min_length=1,max_length=8)


def entries(db,pid,eid):
    project_row(db,pid)
    if one(db,'experiments',eid)['project']!=pid:
        raise KeyError('이 프로젝트의 실험이 아닙니다.')
    for t in trials(db,eid):
        if t['state']=='done':
            for ep in json.loads(t['episodes']):
                yield dict(trial=t['id'],seed=t['seed'],condition=ep['condition'],case=ep['case'],
                           episode_sha256=fingerprint(ep))


def identity(value):
    return (value['trial'],value['seed'],value['condition'],value['case'],value['episode_sha256'])


def verify_clock(path, decoded, fps):
    """Check packet presentation timestamps, not just the declared frame rate."""
    import imageio_ffmpeg
    try:
        result=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-copyts',
            '-protocol_whitelist','file,pipe','-i',str(path),'-map','0:v:0','-c:v','copy',
            '-frames:v',str(decoded+1),'-f','framecrc','-'],check=True,capture_output=True,text=True,timeout=30)
        lines=result.stdout.splitlines()
        unit=float(Fraction(next(s.split(':',1)[1].strip() for s in lines if s.startswith('#tb 0:'))))
        times=sorted(int(s.split(',')[2])*unit for s in lines if s.startswith('0,'))
    except (OSError,ValueError,IndexError,StopIteration,ZeroDivisionError,subprocess.SubprocessError) as exc:
        raise ValueError('영상 프레임의 시각을 확인할 수 없습니다.') from exc
    if len(times)!=decoded or any(abs(t-i/fps)>max(.0011,1.1*unit) for i,t in enumerate(times)):
        raise ValueError('시각이 0초부터 일정한 간격으로 기록된 영상이 필요합니다.')


def attach(store,pid,eid,file,*,only_trial=None):
    if file.is_symlink() or not file.is_file() or file.stat().st_size>16*1024**2:
        raise ValueError('16 MiB 이하의 일반 영상 목록 파일이 필요합니다.')
    raw=json.loads(file.read_text())
    if not isinstance(raw,list) or not 1<=len(raw)<=128:
        raise ValueError('영상 목록은 1~128건이어야 합니다.')
    with store.connect() as db:
        generation=project_row(db,pid)['generation']
        known={identity(x) for x in entries(db,pid,eid)}
    root=store.root/'research-media'/fingerprint(pid)
    if root.is_symlink() or root.parent.is_symlink():
        raise ValueError('영상 보관 폴더를 확인하세요.')
    root.mkdir(parents=True,exist_ok=True)
    pending={}
    with TemporaryDirectory(dir=root) as temp:
        for item in raw:
            clip=Clip.model_validate(item)
            doc=clip.model_dump(exclude={'file'})
            if identity(doc) not in known or (only_trial is not None and clip.trial!=only_trial):
                raise ValueError('작업, 시드, 평가 조건, 시행 번호 또는 평가 해시가 다릅니다.')
            if len({s.name for s in clip.signals})!=len(clip.signals) or any(
                    len(s.values)!=len(clip.times) for s in clip.signals):
                raise ValueError('신호 이름의 중복 또는 시간축 길이를 확인하세요.')
            if clip.times[0]<0 or any(b<=a for a,b in zip(clip.times,clip.times[1:])):
                raise ValueError('신호 시각은 0초 이상이며 증가해야 합니다.')
            src=file.parent/clip.file
            if src.is_symlink() or not src.is_file() or not 0<src.stat().st_size<=256*1024**2:
                raise ValueError('목록과 같은 폴더에 있는 256 MiB 이하의 일반 영상이 필요합니다.')
            dest=root/(clip.sha256+src.suffix)
            copy=Path(temp)/dest.name
            shutil.copyfile(src,copy)
            if digest(copy)!=clip.sha256:
                raise ValueError('영상 파일 해시가 다릅니다.')
            verified=validate_media(copy,doc,list(enumerate(clip.times)))
            verify_clock(copy,verified['decoded_frames'],clip.fps)
            end=clip.start_time+(verified['decoded_frames']-1)/clip.fps
            if end<=clip.start_time or clip.start_time<clip.times[0]-1e-6 or end>clip.times[-1]+1e-6:
                raise ValueError('영상과 신호의 시간 구간을 확인하세요.')
            doc.update(end=end,duration=verified['decoded_frames']/clip.fps)
            rid=fingerprint([pid,eid,doc])[:32]
            key=(clip.trial,clip.condition,clip.case)
            if key in pending:
                raise ValueError('한 시행에 영상이 중복됩니다.')
            pending[key]=(rid,doc,copy,dest)
        # Decode outside the write lock. Re-check lifetime and ownership before publishing.
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            project_row(db,pid,generation=generation)
            current={identity(x) for x in entries(db,pid,eid)}
            for key,(rid,doc,copy,dest) in pending.items():
                if identity(doc) not in current:
                    raise ValueError('평가 기록이 바뀌었습니다.')
                old=db.execute('SELECT id FROM research_replays WHERE trial=? AND condition=? AND case_id=?',key).fetchone()
                if old and old['id']!=rid:
                    raise ValueError('이미 다른 영상이 연결된 시행입니다.')
                if dest.is_symlink() or dest.exists() and digest(dest)!=doc['sha256']:
                    raise ValueError('보관된 영상이 변경됐습니다.')
                if not dest.exists():
                    copy.replace(dest)
                if not old:
                    db.execute('INSERT INTO research_replays VALUES(?,?,?,?,?,?,?)',
                               (rid,*key,dumps(doc),str(dest),doc['sha256']))
    return len(pending)


def lookup(db,eid):
    return {(row['seed'],row['condition'],row['case_id']):row['id'] for row in db.execute("""
        SELECT r.id,t.seed,r.condition,r.case_id FROM research_replays r
        JOIN research_trials t ON r.trial=t.id WHERE t.experiment=? AND t.state='done'""",(eid,))}


def read(store,pid,rid):
    with store.connect() as db:
        db.execute('BEGIN')
        row=one(db,'replays',rid)
        t,exp=trial_context(db,row['trial'],pid)
        doc=json.loads(row['doc'])
        ep=next((item for item in json.loads(t['episodes']) if item['condition']==row['condition']
                 and item['case']==row['case_id']),None)
        if (not ep or t['state']!='done' or fingerprint(ep)!=doc['episode_sha256']
                or fingerprint([pid,exp['id'],doc])[:32]!=rid):
            raise HTTPException(409,'영상과 시행의 연결이 바뀌었습니다.')
    path=Path(row['path'])
    expected=store.root/'research-media'/fingerprint(pid)/(doc['sha256']+path.suffix)
    if (path.suffix not in ('.mp4','.webm') or path!=expected or path.is_symlink()
            or path.parent.is_symlink() or path.parent.parent.is_symlink() or not path.is_file() or digest(path)!=doc['sha256']):
        raise HTTPException(409,'영상이 없거나 변경됐습니다.')
    return path,doc


def install(app,store):
    @app.get('/api/research/{pid}/replay/{rid}')
    def metadata(pid:str,rid:str):
        return read(store,pid,rid)[1]

    @app.get('/api/research/{pid}/replay/{rid}/video')
    def video(pid:str,rid:str):
        return FileResponse(read(store,pid,rid)[0],headers={'Cache-Control':'private, no-store'})


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('project')
    cli.add_argument('experiment')
    cli.add_argument('--attach',type=Path)
    args=cli.parse_args()
    store=Store(DATA)
    init(store)
    if args.attach:
        print('연결한 영상',attach(store,args.project,args.experiment,args.attach))
    else:
        with store.connect() as db:
            print(json.dumps(list(entries(db,args.project,args.experiment)),ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
