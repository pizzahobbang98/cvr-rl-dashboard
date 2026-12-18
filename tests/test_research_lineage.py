"""Verify lineage without a simulator, torch, or real project files."""
import csv
import json

import pytest

from backend.core import Store, digest
from backend.lab_lineage import ARMS, BASE, GROUPS, METRICS, SEEDS, lineage
from backend.research import Project, add_project, add_experiment, init


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return digest(path)


def table(path, rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def archive(tmp_path):
    db=Store(tmp_path/'db')
    init(db)
    base=tmp_path/'archive'
    saved=tmp_path/'progress'
    out=saved/'eval_dev_0024_1'
    trials, actors, raw, common=[],{},{},[]
    for seed in SEEDS:
        model=base/f'models/C-seed{seed}'
        cp=put(model/'last.pt',seed)
        name=model/f'actor-{BASE:010d}.npz'
        actors[str(name)]=put(name,seed*2)
        meta=dict(steps=BASE,checkpoint=dict(sha256=cp),actor=dict(sha256=actors[str(name)]))
        trials.append((seed,'done',meta,[]))
        for arm,(n,end,rew) in GROUPS.items():
            folder=saved/f'{arm}_{seed}'
            cfg=dict(envs=128,horizon=32,training=list(range(n)),termination=end,arm=rew)
            put(folder/'config.json',cfg)
            put(folder/'manifest.json',dict(group=arm,seed=seed,cfg=cfg,input_sha={'relocated/last.pt':cp}))
            f=folder/'actor-0024.npz'
            actors[str(f)]=put(f,[seed,arm,24])
            put(folder/'actor-1024.npz',[seed,arm,1024])
    with db.connect() as conn:
        add_project(conn,Project(name='test',protocol='test',task='test',metrics=[dict(name='x',key='x')]),'r1-motion')
        add_experiment(conn,'r1-motion',dict(mode='archive',arm='C'),trials)
    put(out/'manifest.json',dict(config=dict(evaluation={'anti':{},'bad':{}},
        limits=dict(root_xy_rmse_m=.15,joint_rmse_deg=10.,keypoint_mean_m=.1)),starts=1,actors=actors))
    for seed in SEEDS:
        for clip in ('anti','bad'):
            for arm in ARMS:
                key=dict(seed=seed,clip=clip,arm=arm,start=0)
                src=base/f'models/C-seed{seed}/actor-{BASE:010d}.npz' if arm=='C0' else saved/f'{arm}_{seed}/actor-0024.npz'
                finished=int(arm!='E')
                raw[seed,clip,arm]=dict(**key,steps=2+finished,initial_sha256='a'*64,actor_sha256=digest(src),
                    seconds=.02*(2+finished),passed=finished,finished=finished,joint_deg=10,path_cm=15,key_cm=10)
                common.append(dict(**key,n=2,excluded=finished,**{k:1 for k in METRICS}))
    table(out/'runs.csv',list(raw.values()))
    table(out/'common.csv',common)
    return (lambda:lineage(db,source=base,folder=saved)),saved,out,raw,common


def test_only_verified_rounds_and_no_machine_paths(archive):
    load,saved,out,raw,common=archive
    data=load()
    assert len(data['roots'])==2 and len(data['branches'])==10
    assert all(v['checkpoints']==[24,1024] for v in data['branches'])
    assert [r['update'] for r in data['rounds']]==[24]
    assert data['rounds'][0]['cases'][0]['results']['E']['complete']==0
    assert str(saved.parent) not in json.dumps(data)
    put(saved/'C6_42/actor-0024.npz','changed')
    assert load()['rounds']==[]


def test_incorrect_parent_detached(archive):
    load,saved,out,raw,common=archive
    f=saved/'E_42/manifest.json'
    doc=json.loads(f.read_text())
    doc['input_sha']={'last.pt':'b'*64}
    put(f,doc)
    data=load()
    assert data['missing']==1 and data['skipped']==1
    assert ('E',42) not in {(b['group'],b['seed']) for b in data['branches']}


@pytest.mark.parametrize('fault',['duplicate','unmatched','bad-time','wrong-score','nonfinite','missing','negative','nonfinite-early'])
def test_inconsistent_evaluations_are_not_displayed(archive,fault):
    load,saved,out,raw,common=archive
    values=list(raw.values())
    if fault=='duplicate':values.append(values[-1])
    if fault=='unmatched':values[0]['initial_sha256']='b'*64
    if fault=='wrong-score':values[0]['passed']=0
    if fault=='bad-time':common[1]['n']=1
    if fault=='nonfinite':common[0]['joint_deg']='nan'
    if fault=='negative':values[0]['path_cm']=-1
    if fault=='nonfinite-early':next(r for r in values if not r['finished'])['joint_deg']='nan'
    if fault=='missing':common.pop()
    table(out/'runs.csv',values)
    table(out/'common.csv',common)
    assert load()['rounds']==[]
