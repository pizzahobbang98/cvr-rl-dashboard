"""Build a local, read-only comparison without opening the user's experiment ledger."""
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core import ROOT, Store
from backend.lab_preview import build
from backend.research import Project, add_experiment, add_project, init, validate_episodes


def populate(store):
    init(store)
    spec = Project(name='합성 예제 · 균형 회복', task='외력을 받은 뒤 목표 자세로 복귀',
                   protocol='합성 조건 v1', conditions=['평지'], metrics=[
        dict(key='distance', name='목표까지 거리', unit='cm'),
        dict(key='complete', name='완주율', unit='%', goal='max'),
        dict(key='seconds', name='유지 시간', unit='초', goal='max'),
    ], description='학습률을 낮추면 목표에 더 가까워질까?')
    with store.connect() as db:
        pid = add_project(db, spec, 'sample')
        for name, rate, results in [
            ('기존 설정', .001, [[10,10,10], [10,10,10], [10,10,10]]),
            ('학습률 조정', .0005, [[14,None,None], [8,8,8], None]),
        ]:
            jobs = []
            for seed, distances in enumerate(results):
                if distances is None:
                    jobs.append((seed, 'failed', {'error':'합성 오류'}, []))
                    continue
                episodes = [dict(condition='평지', case=i, metrics=dict(
                    distance=d if d is not None else 0, complete=100 if d is not None else 0,
                    seconds=8 if d is not None else 1)) for i,d in enumerate(distances)]
                validate_episodes(episodes, spec.model_dump(), [0,1,2])
                jobs.append((seed, 'done', {}, episodes))
            plan = dict(name=name, question=spec.description, protocol=spec.protocol, mode='archive',
                        code='demo-v1', changes={'learning_rate':rate}, eval_seeds=[0,1,2])
            add_experiment(db, pid, plan, jobs)


def demo(output):
    output.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as folder:
        store = Store(Path(folder))
        populate(store)
        html = build(store,local=False).read_bytes()
    for i in range(1,10000):
        path = output/('demo.html' if i==1 else f'demo-{i}.html')
        try:
            with path.open('xb') as out:
                out.write(html)
            return path
        except FileExistsError:
            continue
    raise FileExistsError('예제 파일이 너무 많습니다.')


if __name__=='__main__':
    print(demo(ROOT/'artifacts'))
