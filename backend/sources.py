"""Read archived function definitions with AST; never import task modules."""
import ast
from pathlib import Path
from .core import digest


def reward_sources(policy):
    root=Path(policy['root']);modules={};result=[]
    for spec in policy.get('reward_specs',[]):
        for func in [spec.get('func'),spec.get('params',{}).get('original')]:
            if isinstance(func,str) and ':' in func:modules.setdefault(func.split(':')[0],[]).append(func.split(':')[1])
    for module,names in modules.items():
        relative=Path(*module.split('.')).with_suffix('.py');snapshot=root/'source_snapshot'
        candidates=list(snapshot.glob(f'**/{relative}')) if snapshot.is_dir() else []
        if not candidates and (root/'training_params'/relative.name).is_file():candidates=[root/'training_params'/relative.name]
        if not candidates:continue
        path=sorted(candidates,key=lambda p:len(str(p)))[0].resolve()
        if not path.is_relative_to(root.resolve()) or path.stat().st_size>8*1024**2:continue
        source=path.read_text(errors='replace');lines=source.splitlines()
        try:tree=ast.parse(source)
        except SyntaxError:continue
        for node in tree.body:
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and node.name in names:
                start=min([node.lineno]+[d.lineno for d in node.decorator_list]);end=min(node.end_lineno or node.lineno,start+450)
                result.append({'symbol':f'{module}:{node.name}','path':str(path),'sha256':digest(path),'line':start,'code':'\n'.join(lines[start-1:end]),'truncated':(node.end_lineno or node.lineno)>end,'provenance':'archived_source_text'})
    return result
