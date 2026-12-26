"""Native VM admission. Inputs are explicit evidence, not guesses from low CPU."""
def decide(sample, state):
    now=sample['at']
    def reset(reason):
        return dict(at=now,seconds=0,action='keep',reason=reason)
    if sample.get('managed_off'):
        if sample.get('native_pending') is not False:
            action='wake' if sample.get('restore_ok') is True else 'drain'
            return dict(at=now,seconds=0,action=action,reason='native_request')
        return reset('standby')
    for k in ('identity','fresh','leases_clear','sessions_clear','solvers_clear',
              'background_clear','wake_link','can_add'):
        if sample.get(k) is not True:return reset(k)
    if sample.get('native_pending') is not False:return reset('native_request')
    elapsed=now-state.get('at',now)
    seconds=0
    if state.get('reason')=='idle' and 0<elapsed<=90:
        seconds=state['seconds']+elapsed
    return dict(at=now,seconds=seconds,action='shutdown' if seconds>=600 else 'keep',reason='idle')
