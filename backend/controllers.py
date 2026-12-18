"""Register conventional controller code without inventing learned weights."""
from pathlib import Path
from .core import read_config,uid
from .sessions import within


def import_controller(store,root):
    root=Path(root).resolve();doc=read_config(root/'controller.json')
    if doc.get('schema_version')!=1 or doc.get('kind')!='controller':raise ValueError('제어기 명세를 확인하세요.')
    source=within(root,doc['code'])
    components=[(entry,within(root,entry['path'])) for entry in doc.get('execution_stack',[])]
    if not doc.get('name') or len({entry['name'] for entry,_ in components})!=len(components):raise ValueError('제어기 이름과 구성 이름을 확인하세요.')
    pid=uid('controller',root)
    policy={k:v for k,v in doc.items() if k not in ['id','root','code','model','model_source','controller_source','execution_stack','schema_version']}
    policy.update(id=pid,root=str(root),controller_source=store.register_file(pid,source),controller_manifest=store.register_file(pid,root/'controller.json'),
        execution_stack=[{k:v for k,v in entry.items() if k!='path'}|store.register_file(pid,path) for entry,path in components])
    store.save_policy(policy)
    return policy
