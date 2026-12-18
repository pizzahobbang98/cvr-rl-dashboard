"""Called with the R1 training interpreter. No imports from an HTTP-supplied path."""
from pathlib import Path
import sys
import json


def load(path,seed,arm):
    import torch
    obj=torch.load(path,map_location='cpu',weights_only=True)
    if obj['arm']!=arm or obj['seed']!=seed:raise ValueError('체크포인트의 정책 또는 학습 시드가 다릅니다.')
    return obj


def actor_arrays(state):
    return {f'{letter}{i}':state['policy'][f'actor.{i*2}.{key}'].detach().cpu().numpy()
            for i in range(3) for letter,key in [('w','weight'),('b','bias')]}


if __name__=='__main__':
    request=json.loads(Path(sys.argv[1]).read_text())
    seed=request['seed'];arm=request['arm'];parent=Path('parent.pt')
    if request['mode']=='evaluate':
        import numpy as np
        np.savez('actor.npz',**actor_arrays(load(parent,seed,arm)))
    else:
        # Run the unmodified training script in an isolated, freshly created directory.
        sys.path.insert(0,str(Path.cwd()))
        import train
        if request['mode']=='finetune':
            original=train.build
            state=load(parent,seed,arm)
            def build(*args,**kwargs):
                alg=original(*args,**kwargs)
                alg.policy.load_state_dict(state['policy'],strict=True)
                return alg
            train.build=build
        sys.argv=['train.py',arm,'--seed',str(seed),'--steps',str(request['steps']),
                  '--out',str(Path('model').resolve()),'--device','cuda:0']
        train.main()
