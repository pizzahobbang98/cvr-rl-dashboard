"""Small, deterministic CPU integration fixture. No robot and no GPU."""
import json
from pathlib import Path
from random import Random
import sys

stage,source=sys.argv[1:]
req=json.loads(Path(source).read_text())
model=Path('model.bin')
if stage=='train':
    value=(float(Path(req['parent_file']).read_text()) if req['parent_file']
           else Random(req['seed']).uniform(-.5,.5))
    if not 0<req['config']['rate']<1:raise ValueError('rate must be in (0,1)')
    for _ in range(min(req['steps'],1000)):
        value+=req['config']['rate']*(1.-value)
    model.write_text(str(value))
elif stage=='evaluate':
    if req['mode']=='evaluate':model=Path(req['parent_file'])
    value=float(model.read_text())
    episodes=[{'condition':'합성 검증','case':idx,
               'metrics':{'error':abs(value-1+Random(idx).uniform(-.01,.01))}}
              for idx in req['eval_seeds']]
    Path('result.json').write_text(json.dumps(dict(protocol=req['protocol'],seed=req['seed'],
                                     steps=min(req['steps'],1000),episodes=episodes)))
else:raise ValueError(stage)
