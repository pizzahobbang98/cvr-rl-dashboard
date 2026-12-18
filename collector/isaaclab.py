"""Explicit, read-only adapter for already computed Isaac Lab transition values."""
from .recorder import plain


def capture_transition(recorder,env,*,step,obs_t,action_t,reward_t,terminated,truncated,
                       env_id=0,episode_id=0,time_s=None,policy_version=None):
    """Call after the existing env step; obs_t/action_t must be its original inputs.

    Does not invoke a manager compute(), reset(), forward(), or optimizer.
    RewardManager getter exposes weighted rates in supported Isaac Lab versions.
    """
    base=getattr(env,'unwrapped',env)
    if not hasattr(base,'reward_manager'):raise ValueError('managed reward_manager가 없습니다. 명시적 reward_terms를 Recorder.record에 전달하세요.')
    dt=float(base.step_dt)
    if dt<=0:raise ValueError('step_dt는 양수여야 합니다.')
    terms={name:float(values[0])*dt for name,values in base.reward_manager.get_active_iterable_terms(env_id)}
    def select(value):
        if isinstance(value,dict):return {k:select(v) for k,v in value.items()}
        return value[env_id] if hasattr(value,'shape') and len(value.shape)>0 else value
    return recorder.record(step=step,env_id=env_id,episode_id=episode_id,time_s=time_s,
                           observations=select(obs_t),action=select(action_t),reward=plain(select(reward_t)),
                           reward_terms=terms,terminated=bool(select(terminated)),truncated=bool(select(truncated)),policy_version=policy_version)
