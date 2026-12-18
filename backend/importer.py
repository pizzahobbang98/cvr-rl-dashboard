from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import yaml

from .core import Store, clean, digest, flatten, read_config, uid
from .model_bundle import inventory, regular


def model_graph(path):
    import onnx
    from onnx import numpy_helper
    model = onnx.load(str(path), load_external_data=False)
    try:
        model = onnx.shape_inference.infer_shapes(model, data_prop=False)
    except (ValueError,RuntimeError,onnx.shape_inference.InferenceError):
        pass
    graph = model.graph
    def shape(info):
        return [d.dim_value if d.dim_value else d.dim_param or '?' for d in info.type.tensor_type.shape.dim]
    shapes = {v.name:shape(v) for v in [*graph.input,*graph.value_info,*graph.output]}
    weights = {v.name: v for v in graph.initializer}
    nodes, edges = [], []
    producers = {}
    for i, value in enumerate(graph.input):
        if value.name in weights: continue
        node = {'id': f'input-{i}', 'name': value.name, 'op': 'Input', 'shape': shape(value), 'parameters': 0, 'attributes': {}}
        nodes.append(node); producers[value.name] = node['id']
    total = sum(math.prod(v.dims) for v in weights.values())
    for i, node in enumerate(graph.node):
        node_id = f'node-{i}'
        params = [weights[name] for name in node.input if name in weights]
        hist = None
        if params and not params[0].external_data:
            try:
                arr = numpy_helper.to_array(params[0]).ravel()
                sample = arr[::max(1, arr.size // 30000)].astype(float)
                sample = sample[np.isfinite(sample)]
                if sample.size:
                    counts, bins = np.histogram(sample, bins=32)
                    hist = {'counts': counts.tolist(), 'bins': bins.tolist(), 'mean': float(sample.mean()), 'std': float(sample.std()), 'sample_count': len(sample), 'total_count': arr.size}
            except (ValueError, OSError): pass
        attrs = {}
        for a in node.attribute:
            value = onnx.helper.get_attribute_value(a)
            if isinstance(value, bytes): value = value.decode(errors='replace')
            if not isinstance(value, onnx.TensorProto): attrs[a.name] = clean(value)
        nodes.append({'id': node_id, 'name': node.name or f'{node.op_type} {i}', 'op': node.op_type,
                      'inputs': list(node.input), 'outputs': list(node.output), 'attributes': attrs,
                      'output_shapes': [shapes.get(name) for name in node.output],
                      'weight_shapes': [list(p.dims) for p in params], 'parameters': sum(math.prod(p.dims) for p in params), 'histogram': hist})
        for name in node.input:
            if name in producers: edges.append({'source': producers[name], 'target': node_id})
        for name in node.output: producers[name] = node_id
    for i, value in enumerate(graph.output):
        node_id = f'output-{i}'
        nodes.append({'id': node_id, 'name': value.name, 'op': 'Output', 'shape': shape(value), 'parameters': 0, 'attributes': {}})
        if value.name in producers: edges.append({'source': producers[value.name], 'target': node_id})
    return {'kind': 'exported_onnx_graph', 'nodes': nodes, 'edges': edges, 'total_parameters': total,
            'inputs': [{'name': v.name, 'shape': shape(v), 'dtype': onnx.TensorProto.DataType.Name(v.type.tensor_type.elem_type)} for v in graph.input if v.name not in weights],
            'outputs': [{'name': v.name, 'shape': shape(v), 'dtype': onnx.TensorProto.DataType.Name(v.type.tensor_type.elem_type)} for v in graph.output]}


def config_specs(env):
    observations = []
    for field in ('observations','rewards'):
        if env.get(field) and not isinstance(env[field],dict):
            raise ValueError('환경 설정의 관측과 보상 항목은 이름과 값으로 구성해야 합니다.')
    for group_name, group in (env.get('observations') or {}).items():
        if not isinstance(group, dict): continue
        for name, spec in group.items():
            if isinstance(spec, dict) and ('func' in spec or 'params' in spec):
                observations.append({'group': group_name, 'name': name, **spec})
    rewards = []
    for name, spec in (env.get('rewards') or {}).items():
        if isinstance(spec, dict) and 'weight' in spec: rewards.append({'name': name, **spec})
    return observations, rewards


def numeric(value):
    if value is None or value == '': return None
    if isinstance(value, str) and value.lower() in ['true', 'false']: return 1.0 if value.lower() == 'true' else 0.0
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError): return None


def inferred_unit(name):
    if name.startswith(('q_art_','target_art_')):return 'rad'
    if name.startswith('dq_art_') or name in ['wx','wy','wz','omega_platform']:return 'rad/s'
    if name.startswith('tau_est_art_'):return 'N·m'
    if name in ['ax','ay','az']:return 'm/s²'
    if name.endswith('_m'):return 'm'
    if name.endswith(('_rad', '_angle')) or 'yaw_rad' in name: return 'rad'
    if name.endswith('_s') or name in ['time_s', 'motion_s']: return 's'
    if 'force' in name: return 'N'
    if name in ['x','y','z'] or re.search(r'_foot_[xyz]$', name): return 'm'
    if re.match(r'^v[xyz]_', name) or name.startswith('relative_v'): return 'm/s'
    return ''


def import_csv(store: Store, policy_id, path: Path, metadata=None):
    path = path.resolve(); source = store.register_file(policy_id, path)
    run_id = uid(policy_id, str(path), source['sha256'])
    metadata = dict(metadata or {})
    summary = path.parent / 'summary.json'
    if summary.exists(): metadata = {**read_config(summary), **metadata}
    columns = defaultdict(list); counts = defaultdict(int); episodes = defaultdict(int); last_time = {}; boundaries = defaultdict(bool)
    with path.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        names = reader.fieldnames or []
        if len(names) > 4096: raise ValueError('CSV 열이 4096개를 초과합니다.')
        signal_names = [n for n in names if n not in ['env','env_id','episode','episode_id','step','step_id','timestamp']]
        for row in reader:
            env = str(row.get('env_id', row.get('env', '0')))
            time = numeric(row.get('time_s', row.get('elapsed_s', row.get('time', row.get('timestamp')))))
            explicit_episode = row.get('episode_id', row.get('episode'))
            if explicit_episode is not None: episode = str(explicit_episode)
            else:
                if boundaries[env] or (time is not None and env in last_time and time < last_time[env]): episodes[env] += 1
                episode = str(episodes[env])
            key = (env, episode)
            step = numeric(row.get('step_id', row.get('episode_step', row.get('step'))))
            if step is None: step = counts[key]
            columns['_step'].append(int(step)); columns['_time'].append(time)
            columns['_env'].append(env); columns['_episode'].append(episode)
            for name in signal_names: columns[name].append(numeric(row.get(name)))
            counts[key] += 1
            if time is not None: last_time[env] = time
            # transition_done is preserved as an event; it is not necessarily a reset.
            boundaries[env] = str(row.get('terminated','')).lower() in ['1','true'] or str(row.get('truncated','')).lower() in ['1','true']
    if not columns: raise ValueError('CSV에 읽을 데이터가 없습니다.')
    reward_fields = [n for n in signal_names if n.startswith('reward_') and n != 'reward_total']
    max_residual = None; validated_rows=0
    if reward_fields and 'reward_total' in columns:
        sums = np.sum([[v if v is not None else np.nan for v in columns[n]] for n in reward_fields], axis=0)
        total = np.asarray([v if v is not None else np.nan for v in columns['reward_total']])
        residual = np.abs(sums-total)
        finite = residual[np.isfinite(residual)]
        if finite.size:max_residual = float(finite.max());validated_rows=int(finite.size)
    run = {'id': run_id, 'policy_id': policy_id, 'kind': 'telemetry', 'name': metadata.get('name') or path.parent.name,
           'axis': 'episode_step', 'source': source, 'rows': len(columns['_step']), 'metadata': metadata,
           'signals': [{'name': n, 'unit': inferred_unit(n), 'scope': 'transition', 'provenance': 'measured', 'invalid_count': sum(v is None for v in columns[n])} for n in signal_names],
           'episodes': [{'env': e, 'episode': ep, 'count': c} for (e,ep),c in sorted(counts.items())],
           'reward_fields': reward_fields, 'reward_semantics': metadata.get('reward_semantics', 'recorded_contribution' if path.name == 'static_trace.csv' else 'unknown'),
           'reward_residual_max': max_residual, 'reward_validated_rows':validated_rows, 'sensor_frames': [], 'imported_at': datetime.now(timezone.utc).isoformat()}
    store.save_run(run, dict(columns)); return run


def import_tensorboard(store, policy_id, path):
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    source = store.register_file(policy_id, path)
    accumulator = EventAccumulator(str(path), size_guidance={'scalars': 0}); accumulator.Reload()
    tags = accumulator.Tags().get('scalars', [])
    if not tags: return None
    runs=[]
    # RSL-RL writes */time tags using elapsed seconds in Event.step, while the
    # other series use learner updates. Never merge these incompatible axes.
    for axis, axis_tags in [('update',[t for t in tags if not t.endswith('/time')]),
                            ('elapsed_seconds',[t for t in tags if t.endswith('/time')])]:
        if not axis_tags:continue
        by_step=defaultdict(dict)
        for tag in axis_tags:
            for record in accumulator.Scalars(tag):
                by_step[record.step][tag]=clean(record.value)
                by_step[record.step]['_time']=record.wall_time
        columns={k:[] for k in ['_step','_time','_env','_episode',*axis_tags]}
        for step in sorted(by_step):
            row=by_step[step]
            for key in columns:
                columns[key].append(step if key=='_step' else 'learner' if key=='_env' else '0' if key=='_episode' else row.get(key))
        run={'id':uid(policy_id,path,source['sha256'],axis),'policy_id':policy_id,'kind':'training',
             'name':path.parent.name+(' · elapsed seconds' if axis=='elapsed_seconds' else ' · updates'),
             'axis':axis,'source':source,'rows':len(by_step),'metadata':{'aggregation':'original_logger',
             'warning':'Episode_Reward/*는 시간 정규화 집계값이며 per-step 보상과 다릅니다. */time 채널은 경과 초 축으로 분리했습니다.'},
             'signals':[{'name':tag,'unit':'','scope':axis,'provenance':'logger_aggregate','invalid_count':sum(v is None for v in columns[tag])} for tag in axis_tags],
             'episodes':[{'env':'learner','episode':'0','count':len(by_step)}],'sensor_frames':[]}
        store.save_run(run,columns);runs.append(run)
    return runs


def import_evaluations(store, policy_id, root, candidates=None):
    count = 0
    evaluation_root = root / 'evaluation'
    if not evaluation_root.exists(): return count
    folder=root/'checkpoint'
    selected_checkpoints={p.name for p in folder.glob('*.pt') if p.is_file() and not p.is_symlink()} if folder.resolve()==folder else set()
    if candidates is None:
        candidates = inventory(root)['evaluations']
    for candidate in candidates:
        path = regular(root,candidate['name'])
        if path.stat().st_size > 32*1024*1024: continue
        try: data = read_config(path)
        except (ValueError, json.JSONDecodeError, OSError): continue
        # Preserve protocol and source. Only accept explicit, top-level seed-based runs.
        if not isinstance(data, dict) or 'seed' not in data or not any(k in data for k in ['envs','num_envs','num_episodes','episodes']): continue
        metrics = {k: clean(v) for k,v in data.items() if isinstance(v,(int,float)) and k not in ['seed','envs','num_envs','policy_observation_dim']}
        if not metrics: continue
        store.register_file(policy_id, path)
        probe = data.get('physics_probe', {})
        if not isinstance(probe,dict): continue
        protocol = {'task': data.get('task'), 'envs': data.get('envs', data.get('num_envs')), 'physics_probe': probe,
                    'folder': str(path.parent.relative_to(evaluation_root)), 'checkpoint': data.get('checkpoint'),
                    'training_seed_known': False}
        checkpoint_name=Path(str(data.get('checkpoint','unknown'))).name
        protocol['checkpoint_matches_selected']=checkpoint_name in selected_checkpoints
        condition={'task':protocol['task'],'envs':protocol['envs'],'physics_probe':probe,'checkpoint':checkpoint_name,'folder':protocol['folder']}
        protocol['condition_id']=uid(json.dumps(condition,sort_keys=True))
        friction=probe.get('static_friction')
        protocol['condition_label']=f'{checkpoint_name} · μ={friction if friction is not None else "미명시"} · {protocol["folder"]}'
        store.save_evaluation(policy_id, path, {'name': path.stem, 'seed': data['seed'], 'seed_role': 'evaluation', 'metrics': metrics, 'protocol': protocol,
                                              'raw': data, 'source_sha256': digest(path)})
        count += 1
    return count


def import_bundle(store: Store, root: Path, name=None, training=True, *, model=None, revision=None, desktop_identity=None):
    if desktop_identity is not None:
        from .desktop_picker import check_folder
        check_folder(root, desktop_identity)
    else:
        root = root.expanduser().resolve()
    files = inventory(root)
    if revision is not None and files['revision']!=revision:
        raise ValueError('미리보기 이후 파일이 바뀌었습니다. 목록을 새로 확인하세요.')
    choices = [item['name'] for item in files['models']]
    if model is None and len(choices)>1:
        raise ValueError('ONNX가 여러 개입니다. 분석할 파일을 선택하세요.')
    if model is not None and model not in choices:
        raise ValueError('미리보기에 있는 ONNX 모델을 선택하세요.')
    if not any(files[key] for key in ('models','settings','logs','evaluations','checkpoints','other_logs')):
        raise ValueError('인식한 모델, 설정 또는 로그가 없습니다.')
    selected = model or (choices[0] if choices else None)
    source = regular(root,selected) if selected else None
    warnings=[]
    configs = {}
    for item in files['settings']:
        if item['role']=='config':
            continue
        try:
            data = read_config(regular(root,item['name']))
            if not isinstance(data,dict):
                raise ValueError('설정 파일의 최상위 값은 객체여야 합니다.')
            configs[item['role']]=data
        except yaml.YAMLError as exc:
            raise ValueError(f"{item['name']}의 YAML 형식을 확인하세요.") from exc
        except (ValueError,OSError) as exc:
            if item['role']!='io':
                raise
            warnings.append('model_io.json을 읽을 수 없습니다.')
    manifest,agent,env,deploy,provenance=[configs.get(k,{}) for k in ('manifest','agent','environment','deployment','provenance')]
    sha = digest(source) if source else None
    policy_id = uid(root)
    # A second export (or changed weights) gets its own catalogue identity.
    # Never silently replace the model that other projects already reference.
    with store.connect() as db:
        previous=db.execute('SELECT document FROM policies WHERE id=?',(policy_id,)).fetchone()
    alternate=False
    if previous:
        old=json.loads(previous[0])
        saved=old.get('model_source') or {}
        if saved.get('sha256')!=sha or (source and saved.get('path')!=str(source)) or old.get('kind') or old.get('execution_stack'):
            policy_id=uid(root,selected,sha)
            alternate=True
    graph = None
    model_source = {}
    if source:
        try:
            graph=model_graph(source)
        except Exception as exc:
            warnings.append(f'ONNX 구조 읽기 실패 · {type(exc).__name__}')
        model_source=store.register_file(policy_id,source)
        if model_source['sha256']!=sha:
            raise ValueError('모델이 변경됐습니다. 다시 확인하세요.')
    observations, rewards = config_specs(env)
    for item in files['settings']:
        if item['role']!='config':
            store.register_file(policy_id,regular(root,item['name']))
    policy_info = manifest.get('policy', {}) if isinstance(manifest,dict) else {}
    if not isinstance(policy_info,dict): policy_info = {}
    model_inputs = graph['inputs'] if graph else []
    model_outputs = graph['outputs'] if graph else []
    display = name or manifest.get('release') or root.name
    if not name and len(choices)>1:
        display=f'{display} · {selected}'
    if len(choices)>1 and (files['logs'] or files['evaluations']):
        warnings.append('ONNX가 여러 개라 학습 로그와 평가 결과를 자동으로 연결하지 않았습니다.')
    policy = {'id': policy_id, 'name': str(display), 'root': str(root), 'algorithm': (agent['algorithm'].get('class_name','unknown') if isinstance(agent.get('algorithm'),dict) else str(agent.get('algorithm') or 'unknown')),
              'manifest': manifest, 'config': {'agent': agent,'environment': env,'deployment': deploy}, 'provenance': provenance,
              'model': graph, 'model_source': model_source, 'inputs': model_inputs, 'outputs': model_outputs,
              'observation_specs': observations, 'reward_specs': rewards, 'warnings': warnings,
              'control_dt': policy_info.get('control_period_s') or (env.get('sim',{}).get('dt',0)*env.get('decimation',1) if isinstance(env.get('sim'),dict) else None),
              'imported_at': datetime.now(timezone.utc).isoformat(), 'data_origin': 'local_real_artifacts'}
    if alternate:
        policy['catalog_key']='model:'+policy_id
    policy['bundle']={'model':selected,'settings':files['settings'],'logs':files['logs'][:files['log_limit']] if training and len(choices)<=1 else [],
                      'other_logs':files['other_logs'],
                      'checkpoints':files['checkpoints'],'evaluation_candidates':len(files['evaluations'])}
    if desktop_identity is not None:
        check_folder(root, desktop_identity)
        policy['bundle']['desktop_identity'] = desktop_identity
    from .model_channels import channel_map
    policy['channels']=channel_map(policy,configs.get('io'))
    store.save_policy(policy)
    eval_count = import_evaluations(store,policy_id,root,files['evaluations']) if len(choices)<=1 else 0
    if training and len(choices)<=1:
        for item in files['logs'][:files['log_limit']]:
            path = regular(root,item['name'])
            try: import_tensorboard(store,policy_id,path)
            except Exception as exc: warnings.append(f'학습 로그 {path.name}: {exc}')
    policy['evaluation_count'] = eval_count
    store.save_policy(policy)
    return policy
