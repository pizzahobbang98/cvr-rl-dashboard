"""Describe flat ONNX feature axes without inferring their physics from width."""
UNKNOWN = '미확인'
MAX_WIDTH = 4096


def label(value):
    return value.strip() if isinstance(value,str) and value.strip() else UNKNOWN


def expand(fields, width):
    if not isinstance(fields,list):
        return []
    rows = []
    for item in fields:
        if not isinstance(item,dict) or label(item.get('name'))==UNKNOWN:
            return []
        parts = item.get('components')
        if parts is not None and (not isinstance(parts,list) or any(label(p)==UNKNOWN for p in parts)):
            return []
        size = item.get('size',len(parts) if parts is not None else 1)
        if type(size)!=int or size<1 or size>width-len(rows) or (parts is not None and size!=len(parts)):
            return []
        unit = label(item.get('unit'))
        mode = item.get('transform')
        transform, tensor_unit = UNKNOWN, UNKNOWN
        if mode=='identity':
            transform, tensor_unit = '원값', unit
        elif mode=='standardized':
            transform, tensor_unit = '표준화', '무차원'
        elif mode=='scaled':
            transform, tensor_unit = '배율 적용', label(item.get('tensor_unit'))
        for i in range(size):
            part = parts[i] if parts else ('—' if size==1 else str(i))
            rows.append(dict(index=len(rows),quantity=item['name'],component=part,
                             unit=unit,transform=transform,tensor_unit=tensor_unit))
    return rows if len(rows)==width else []


def describe(tensor, side, spec, sha):
    shape = tensor.get('shape') or []
    info = dict(name=tensor['name'],shape=shape,dtype=tensor.get('dtype'),rows=[])
    if len(shape) not in (1,2) or type(shape[-1])!=int or not 0<shape[-1]<=MAX_WIDTH:
        return dict(**info,message='차원별 표는 길이가 고정된 벡터 또는 배치별 벡터만 지원합니다. 최대 4,096개입니다.')
    info['width'] = shape[-1]
    if spec is None:
        return dict(**info,message='차원별 명세가 없습니다. 직접 입력하거나 model_io.json을 연결하세요.')
    if not sha or not isinstance(spec,dict) or spec.get('model_sha256')!=sha:
        return dict(**info,message='model_io.json의 모델 해시가 일치하지 않습니다.')
    mapping = spec.get(side)
    fields = mapping.get(tensor['name']) if isinstance(mapping,dict) else None
    rows = expand(fields,shape[-1])
    if not rows:
        return dict(**info,message='명세의 텐서 이름, 항목 또는 차원 합을 확인하세요.')
    return dict(info,rows=rows,message='사용자 명세(model_io.json) · 모델 해시와 차원 합 일치')


def channel_map(policy,spec=None):
    sha = (policy.get('model_source') or {}).get('sha256')
    return {side:[describe(t,side,spec,sha) for t in policy.get(side) or []]
            for side in ('inputs','outputs')}
