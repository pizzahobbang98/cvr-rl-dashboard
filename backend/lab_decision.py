"""Descriptive checks against a predeclared, directional paired comparison."""
import math


def check_rule(rule, spec, baseline, results):
    if baseline.get('protocol') != spec['protocol']:
        raise ValueError('판정 기준으로 쓸 실험의 평가 기준이 다릅니다.')
    if not results or any(not ok or rule.condition not in conditions for ok,conditions in results):
        raise ValueError('선택한 조건에서 모든 작업을 완료한 기준 실험이 필요합니다.')
    if spec.get('conditions') and rule.condition not in spec['conditions']:
        raise ValueError('프로젝트에 없는 평가 조건입니다.')
    metrics = {m['key']:m for m in spec['metrics']}
    if rule.metric == rule.guard or (not rule.guard and rule.loss):
        raise ValueError('보호할 지표와 목표 지표를 구분하고 허용 폭을 확인하세요.')
    for key,limit in [(rule.metric,rule.gain),(rule.guard,rule.loss)]:
        if key is not None and (key not in metrics or metrics[key]['unit']=='%' and limit>100):
            raise ValueError('등록한 지표와 변화량의 범위를 확인하세요.')


def assess(rule, left_id, condition, comparison, planned_seeds):
    """No model choice or statistical significance is implied by threshold attainment."""
    if not rule:
        return dict(status='explore', reasons=['비교 실험에 미리 정한 기준이 없습니다.'], checks=[])
    if rule['baseline']!=left_id or rule['condition']!=condition:
        return dict(status='explore', reasons=['미리 정한 기준 실험과 평가 조건을 선택해 주세요.'], checks=[])
    d = comparison
    reasons = []
    if d['verified']!=d['n'] or d['mismatches']:
        reasons.append('초기 상태가 모두 일치하는지 확인할 수 없습니다.')
    if (any(d['excluded']) or any(d['absent']) or 'eval_seeds' in d['diff']
            or any(c['missing']!=0 for c in d['coverage'])
            or any(any(k!='done' for k in states) for states in d['trial_states'])):
        reasons.append('누락되거나 짝이 맞지 않는 시행 또는 미완료 작업이 있습니다.')
    seeds = {v['seed'] for v in d['cases']}
    if seeds != set(planned_seeds or []):
        reasons.append('등록한 학습 시드와 비교 가능한 시드가 다릅니다.')
    if any(d['shared']) or len(seeds)<2:
        reasons.append('학습 시드가 확인된 두 쌍 이상의 모델이 필요합니다.')
    rows = {m['key']:m for m in d['rows']}
    checks = []
    for key,limit in ((rule['metric'],rule['gain']), (rule['guard'],-rule['loss'])):
        if key is None:
            continue
        m = rows[key]
        selected = m['selected']
        if selected['n']!=d['n'] or (d['early'] and key not in ('complete','passed','seconds','success','success_rate','delivered')):
            reasons.append(m['name']+'에 조기 종료가 영향을 줄 수 있습니다.')
        if not d['has_completion'] and key not in ('passed','seconds','success','success_rate','delivered'):
            reasons.append(m['name']+'의 완주 여부를 확인할 수 없습니다.')
        direction = 1 if m['goal']=='max' else -1
        delta = selected['delta']
        if delta is None:
            reasons.append(m['name']+'의 유효한 비교가 없습니다.')
        if (key==rule['metric'] and delta is not None and delta*direction>0
                and any(v['delta']*direction<0 for v in selected['by_seed'])):
            reasons.append('목표 지표가 나빠진 학습 시드가 있습니다.')
        # The primary threshold applies to the equal-seed mean. The guard protects each seed.
        tested = (delta*direction if delta is not None else None) if key==rule['metric'] else min(
            (v['delta']*direction for v in selected['by_seed']), default=None)
        met = tested is not None and (tested>=limit or math.isclose(tested,limit,rel_tol=1e-12,abs_tol=0))
        checks.append(dict(key=key,delta=delta if key==rule['metric'] else
                           (tested*direction if tested is not None else None),met=met))
    status = 'hold' if reasons else 'met' if all(c['met'] for c in checks) else 'miss'
    return dict(status=status,reasons=reasons,checks=checks)
