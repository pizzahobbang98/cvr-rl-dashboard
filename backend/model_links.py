"""Explicit project references. Never use these associations to resume training."""
import json
import os
from pathlib import Path
from fastapi import HTTPException
from pydantic import BaseModel, Field
from .core import digest_stream, dumps
from .research import one, project_card, project_row, trial_context


class Association(BaseModel):
    revision: str
    model_sha256: str | None = None
    policy_id: str
    experiment: str | None = None
    trial: str | None = None
    checkpoint: str | None = Field(default=None,max_length=1024)
    unlink: bool = False


def make_link(db,pid,body,policy,sha):
    link = dict(policy_id=policy['id'],name=policy['name'],experiment=body.experiment,
                trial=body.trial,checkpoint=body.checkpoint,checkpoint_sha256=sha,
                model_sha256=(policy.get('model_source') or {}).get('sha256'))
    if body.experiment:
        exp=one(db,'experiments',body.experiment)
        if exp['project']!=pid:
            raise HTTPException(400,'이 프로젝트에 속한 실험을 선택하세요.')
        link['experiment_name']=json.loads(exp['doc']).get('name')
    if body.trial:
        trial,exp=trial_context(db,body.trial,pid)
        if exp['id']!=body.experiment or trial['state']!='done':
            raise HTTPException(400,'선택한 실험에서 완료된 실행을 선택하세요.')
        link['seed']=trial['seed']
        meta=json.loads(trial['meta'])
        actual=(meta.get('checkpoint') or {}).get('sha256')
        expected=actual or meta.get('reported_checkpoint_sha256')
        if sha:
            if not expected or sha!=expected.lower():
                raise HTTPException(400,'실행 기록과 파일의 체크포인트 해시가 다르거나 기록이 없습니다.')
            link['matched_to']='checkpoint' if actual else 'reported'
    elif sha:
        raise HTTPException(400,'체크포인트를 비교할 실행을 선택하세요.')
    return link


def install(app,store,open_registered):
    @app.post('/api/research/{pid}/models')
    def associate(pid:str,body:Association):
        # Read and hash a selected file outside the write transaction.
        policy=store.policy(body.policy_id)
        if not body.unlink and (policy.get('model_source') or {}).get('sha256')!=body.model_sha256:
            raise HTTPException(409,'분석 중인 모델이 바뀌었습니다. 새로고침하세요.')
        sha=None
        if body.checkpoint and not body.unlink:
            candidates=(policy.get('bundle') or {}).get('checkpoints',[])
            if not any(c['name']==body.checkpoint for c in candidates):
                raise HTTPException(400,'모델 폴더에서 찾은 체크포인트를 선택하세요.')
            try:
                with open_registered(policy,body.checkpoint) as stream:
                    before=os.fstat(stream.fileno())
                    sha=digest_stream(stream)
                    after=os.fstat(stream.fileno())
                current=(Path(policy['root'])/body.checkpoint).stat()
                if not os.path.samestat(after,current) or (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
                    raise HTTPException(409,'검사 중 파일이 변경됐습니다. 다시 확인하세요.')
            except (ValueError,OSError) as exc:
                raise HTTPException(400,'체크포인트 파일을 다시 확인하세요.') from exc
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=project_row(db,pid)
            if project_card(db,row)['revision']!=body.revision:
                raise HTTPException(409,'프로젝트가 바뀌었습니다. 연결 창을 다시 열어 주세요.')
            saved=db.execute('SELECT document FROM policies WHERE id=?',(body.policy_id,)).fetchone()
            if not saved or json.loads(saved[0])!=policy:
                raise HTTPException(409,'모델 정보가 바뀌었습니다. 새로고침하세요.')
            doc=json.loads(row['doc'])
            links=[l for l in doc.get('model_links',[]) if l['policy_id']!=body.policy_id]
            if not body.unlink:
                links.append(make_link(db,pid,body,policy,sha))
            doc['model_links']=links
            db.execute('UPDATE research_projects SET doc=? WHERE id=?',(dumps(doc),pid))
        return {'model_links':links}
