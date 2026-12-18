"""Import completed, portable experiment manifests. Never import executable commands."""
from __future__ import annotations
import argparse
from pathlib import Path
import json
import time

from pydantic import Field, StrictInt, model_validator

from .core import Store, DATA
from .lab_import import checkpoint
from .research import Strict, add_experiment, init, fingerprint, project, validate_episodes


class Record(Strict):
    seed: int | None = Field(strict=True,ge=0)
    steps: int | None = Field(default=None,strict=True,ge=0)
    episodes: list[dict] = Field(min_length=1)
    checkpoint_sha256: str | None = Field(default=None,pattern='^[0-9a-f]{64}$')


class Manifest(Strict):
    project: str = Field(pattern='^[a-zA-Z0-9_-]{1,64}$')
    name: str = Field(min_length=1,max_length=100)
    question: str = Field(min_length=1,max_length=350)
    protocol: str = Field(min_length=1,max_length=120)
    version: str = Field(min_length=1,max_length=100)
    config: dict[str,str|int|float|bool] = Field(max_length=200)
    eval_seeds: list[StrictInt] = Field(min_length=1)
    runs: list[Record] = Field(min_length=1,max_length=128)

    @model_validator(mode='after')
    def validate_runs(self):
        seeds={r.seed for r in self.runs}
        if len(seeds)!=len(self.runs) or (None in seeds and len(seeds)>1):
            raise ValueError('학습 시드가 중복됐거나 미상과 혼합됐습니다.')
        if any(s < 0 for s in self.eval_seeds):raise ValueError('평가 초기조건은 음수일 수 없습니다.')
        if len(set(self.eval_seeds))!=len(self.eval_seeds):raise ValueError('평가 초기조건이 중복됐습니다.')
        return self


def ingest(store,file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size>32*1024**2:
        raise ValueError('32 MiB 이하의 일반 JSON 파일이 필요합니다.')
    raw=file.read_bytes()
    return ingest_bytes(store,raw)


def ingest_bytes(store,raw,*,pid=None,folder_version=None,automatic=False):
    if pid is not None:
        fields=json.loads(raw)
        if not isinstance(fields,dict) or fields.get('project',pid)!=pid:
            raise ValueError('결과 파일의 프로젝트 ID가 이 폴더와 다릅니다.')
        doc=Manifest.model_validate({**fields,'project':pid})
    else:
        doc=Manifest.model_validate_json(raw)
    eid=fingerprint(doc.model_dump())[:20]
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        spec=project(db,doc.project)
        folder=spec.get('_local_folder')
        if folder or pid is not None:
            if not folder or folder['version']!=folder_version or pid!=doc.project:
                raise ValueError('현재 프로젝트에 연결한 폴더의 결과만 등록할 수 있습니다.')
            if automatic and not folder['auto']:
                raise ValueError('자동 수집이 꺼졌습니다.')
        if spec['protocol']!=doc.protocol:raise ValueError('프로젝트의 평가 기준과 다릅니다.')
        if db.execute('SELECT 1 FROM research_experiments WHERE id=?',(eid,)).fetchone():return 0
        rows=[];conditions=None
        for r in doc.runs:
            validate_episodes(r.episodes,spec,doc.eval_seeds)
            scope={e['condition'] for e in r.episodes}
            if conditions is not None and conditions!=scope:raise ValueError('학습 시드별 평가 조건이 다릅니다.')
            conditions=scope
            rows.append((r.seed,'done',dict(config=doc.config,steps=r.steps,
                        version=doc.version,reported_checkpoint_sha256=r.checkpoint_sha256),r.episodes))
        # Retain the exact source even if the producer rotates its file in the future.
        dest=store.root/'research'/'imports'/(eid+'.json')
        dest.parent.mkdir(parents=True,exist_ok=True)
        tmp=dest.with_suffix('.tmp')
        tmp.write_bytes(raw);tmp.replace(dest)
        source=checkpoint(dest)
        for _,_,meta,_ in rows:meta['source']=source
        add_experiment(db,doc.project,dict(name=doc.name,question=doc.question,mode='archive',protocol=doc.protocol,
                                         changes=doc.config,eval_seeds=doc.eval_seeds,code=doc.version),rows,eid=eid)
        return sum(len(row[-1]) for row in rows)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--watch',action='store_true')
    args=parser.parse_args()
    store=Store(DATA);init(store)
    folder=store.root/'research-inbox';folder.mkdir(exist_ok=True)
    print('수집 폴더',folder,flush=True)
    seen={}
    while True:
        errors=0
        for file in sorted(folder.glob('*.json')):
            try:
                stamp=(file.stat().st_mtime_ns,file.stat().st_size)
                if seen.get(file)==stamp:continue
                n=ingest(store,file);seen[file]=stamp
                print(file.name,'추가',n,flush=True)
            except (KeyError,ValueError,OSError) as exc:
                errors+=1
                print(file.name,'등록 실패',str(exc).splitlines()[0][:180],flush=True)
        if not args.watch:return int(errors>0)
        time.sleep(10)


if __name__=='__main__':raise SystemExit(main())
