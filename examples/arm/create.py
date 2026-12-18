"""Build and register an isolated, synthetic example. Does not publish or control anything."""
import csv
import json
import shutil
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper

from backend.core import ROOT, Store, digest
from backend.importer import import_bundle
from backend.sessions import import_session

HERE = Path(__file__).resolve().parent


def create(store):
    root = store.root / 'examples' / 'arm'
    root.mkdir(parents=True, exist_ok=False)
    model_file = root / 'exported' / 'policy.onnx'
    model_file.parent.mkdir()
    # The example uses an identity mapping, with no training or learned weights.
    def tensor(name):
        return helper.make_tensor_value_info(name, TensorProto.FLOAT, [1, 1])

    graph = helper.make_graph([helper.make_node('Identity', ['command'], ['target'])],
                              'example', [tensor('command')], [tensor('target')])
    model = helper.make_model(graph)
    onnx.checker.check_model(model)
    onnx.save(model, model_file)
    (root / 'agent.yaml').write_text('algorithm: {class_name: Identity}\n')
    (root / 'manifest.json').write_text('{"policy":{"control_period_s":0.02}}')
    policy = import_bundle(store, root, name='합성 예제 · 회전 관절')
    run = root / 'recording'
    run.mkdir()
    shutil.copyfile(HERE / 'arm.urdf', run / 'arm.urdf')
    doc = json.loads((HERE / 'session.json').read_text(encoding='utf-8'))
    doc.update(policy_id=policy['id'], model_sha256=digest(model_file))
    with (run / 'trace.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow((HERE / 'trace.csv').read_text().splitlines()[0].split(','))
        angle = 0.0
        for step in range(201):
            target = 0.8 if 50 <= step < 125 else 0.0
            error = target - angle
            reward = 1 - error ** 2
            writer.writerow([0, 0, step, step / 50, angle, target, error, reward, reward])
            if step % 10 == 0:
                # Synthetic points along the arm in a fixed reference frame.
                length = np.linspace(0, 0.46, 32)
                xyz = np.column_stack([length * np.sin(angle), length * 0, 0.11 + length * np.cos(angle)])
                filename = f'points-{step}.npy'
                np.save(run / filename, xyz.astype('float32'))
                doc['sensor_frames'].append({
                    'id': 'arm_points', 'kind': 'pointcloud', 'role': 'reference',
                    'frame_id': 'world', 'env': '0', 'episode': '0',
                    'step': step, 'time_s': step / 50, 'path': filename,
                })
            angle += 0.1 * error
    (run / 'session.json').write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
    return import_session(store, run)


def dashboard_port():
    try:
        port = json.loads((ROOT / 'data' / 'server.json').read_text())['port']
        if type(port) is int and 1 <= port <= 65535:
            return port
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return 18766


if __name__ == '__main__':
    store = Store()
    if (store.root / 'examples' / 'arm').exists():
        raise SystemExit('예제 폴더가 이미 있어 덮어쓰지 않았습니다. 기존 예제를 열거나 새 데이터 경로를 지정하세요.')
    result = create(store)
    print('합성 예제 등록 완료', result['rows'], 'samples', result['session_root'])
    print(f"http://127.0.0.1:{dashboard_port()}/?policy={result['policy_id']}&view=signals")
