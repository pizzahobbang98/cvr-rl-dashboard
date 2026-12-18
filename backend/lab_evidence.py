"""Collect only the local research clips and validated, compact curves for the dashboard."""
import argparse
import csv
import fcntl
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

import numpy as np

from .core import DATA, ROOT, digest
from .lab_import import R1, MAP
from .lab_paths import LOCAL
from .research import PROJECTS


def check(test, message):
    if not test:
        raise ValueError(message)


def archive(db, pid, source):
    ids = {}
    for row in db.execute("""SELECT e.id, e.doc, t.seed, t.meta FROM research_trials t
                           JOIN research_experiments e ON e.id=t.experiment WHERE e.project=?""", (pid,)):
        key, doc, seed, meta = row
        desc, info = json.loads(doc), json.loads(meta)
        if desc['mode'] == 'archive' and info['source']['sha256'] == source:
            ids[key] = desc
    return ids


def r1_data(src, folder, db, unseen=LOCAL['unseen']):
    cfg = json.loads((src/'config.json').read_text())
    data = {'curves': {}, 'traces': {}, 'movies': []}
    for name in ('B42','B43','C42','C43'):
        model = src/'models'/f'{name[0]}-seed{name[1:]}'
        rows = [json.loads(line) for line in (model/'check.jsonl').read_text().splitlines() if line]
        check(all(a['steps']<b['steps'] for a,b in zip(rows,rows[1:])), '학습 스텝 역행')
        check(rows[-1]['steps']==40001536, '장기 학습 최종 스텝 확인 필요')
        data['curves'][name] = [[event['steps'], *[round(event[split][metric],4)
                             for split in ('train','dev') for metric in ('path_cm','joint_deg')]] for event in rows]
    data['settings']={k:cfg[k] for k in ('envs','horizon','learning_rate','gamma','clip','gae','hz','reward_weights')}
    for source, scope in ((src/'eval/long','dev'),(unseen,'new')):
        ids = archive(db,'r1-motion',digest(source/'runs.csv'))
        check(len(ids)==3,'R1 평가 CSV와 등록된 기록이 일치하지 않습니다.')
        data[scope]=ids
        with (source/'runs.csv').open() as file:
            for r in csv.DictReader(file):
                if int(r['run'])!=0:continue
                key = r['policy']+'-'+r['clip']
                f = source/(key+'.npz') if scope=='dev' else source/'tracks'/(r['case_id']+'.npz')
                with np.load(f,allow_pickle=False) as raw:
                    metric = raw['metric'][cfg['lead']:]
                    errors = metric[:,1]*100
                    check(abs(float(np.sqrt(np.mean(errors**2)))-float(r['path_cm']))<.01, key+' 경로 오차 대조 실패')
                    data['traces'][key] = [[round((i+1)/cfg['hz'],3),round(float(v),3)] for i,v in enumerate(errors)]
    return data


def copy_movie(folder, root, key, poster, video):
    for suffix,name in [('jpg' if poster.endswith('.jpg') else 'png',poster),('mp4',video)]:
        inp=root/name
        check(0<inp.stat().st_size<12*1024*1024, '영상 크기 확인 필요')
        target=folder/(key+'.'+suffix)
        shutil.copyfile(inp,target)
        check(digest(inp)==digest(target),'복사 오류')
    return key


def publish(out, folder, updates):
    """Merge under a directory lock so two independent producers cannot lose an entry."""
    if not updates:
        return
    fd = os.open(out, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        index = out/'index.json'
        data = json.loads(index.read_text()) if index.exists() else {}
        data.update(updates)
        for item in folder.iterdir():
            os.replace(item,out/item.name)
        manifest = folder/'index.json'
        manifest.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')))
        manifest.replace(index)
    finally:
        os.close(fd)


def build(out, r1, audio, mapush, unseen=LOCAL['unseen']):
    out.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect((DATA/'catalog.sqlite3').as_uri()+'?mode=ro',uri=True) as db, tempfile.TemporaryDirectory(dir=out) as td:
        # Read the live WAL too. Updating one project must retain the other project's media.
        db.execute('BEGIN')
        active={row[0] for row in db.execute(PROJECTS+' WHERE s.removed IS NULL')}
        data={}
        folder=Path(td)
        if r1 and 'r1-motion' in active:
            details=r1_data(r1,folder,db,unseen)
            copy_movie(folder,audio,'anti','06b_antifragile.jpg','06b_antifragile.mp4')
            details['movies']=['anti']
            data['r1-motion']=details
        if mapush and 'mapush' in active:
            ids=archive(db,'mapush',digest(mapush/'data/pairs.csv'))
            check(len(ids)==2,'MAPush 평가 CSV와 등록된 기록이 일치하지 않습니다.')
            with (mapush/'data/clearance.csv').open() as f:
                points=[[float(r[k]) for k in ('s','offset_mm','yaw_deg','margin_mm')] for r in csv.DictReader(f)]
            check(len(points)==251 and points[0][0]==28.46 and points[-1][0]==33.46,'영상 구간 확인 필요')
            for name,base in [('rack','05_3_rack'),('shift','06_shift')]:
                copy_movie(folder,mapush,name,'poster/'+base+'.png','media/'+base+'.mp4')
            data['mapush']={'dev':ids,'movies':['rack','shift'],'points':points}
        publish(out,folder,data)
    print('자료 검증 완료', list(data))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--r1',type=Path,default=R1)
    parser.add_argument('--media',type=Path,default=LOCAL['media'])
    parser.add_argument('--unseen',type=Path,default=LOCAL['unseen'])
    parser.add_argument('--mapush',type=Path,default=MAP.parents[1])
    args=parser.parse_args()
    build(ROOT/'frontend/public/research-local',args.r1,args.media,args.mapush,args.unseen)
