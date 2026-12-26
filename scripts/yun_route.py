"""Deterministic routing for project producers. Never writes a queue receipt."""
from math import isfinite

def valid_resources(row):
    return all(type(row.get(key)) is int and row[key]>=minimum
               for key,minimum in [('cpus',1),('mem_mib',1),('gpus',0)])

def choose(task, offers, now):
    if task.get('receipt') or task.get('claimed') or task.get('attempted'):
        return 'reconcile'
    if not valid_resources(task) or task.get('ready') is not True or not task.get('work_key') or not task.get('release'):
        return 'hold'
    feasible=[]
    for o in offers:
        if (not valid_resources(o) or type(o.get('at')) not in (int,float)
                or not isinstance(task.get('allowed'),(list,tuple,set))
                or not isinstance(o.get('target'),str) or not o['target']
                or o.get('qualified') is not True or o.get('authorized') is not True
                or o.get('release')!=task['release'] or o.get('work_key')!=task['work_key']
                or o.get('target') not in task['allowed'] or not 0<=now-o['at']<=60
                or task['cpus']>o['cpus'] or task['mem_mib']>o['mem_mib']
                or task['gpus']>o['gpus'] or o.get('storage_ok') is not True):
            continue
        if o.get('backend')=='slurm':
            if not all(type(o.get(k)) is int and o[k]>0
                       for k in ('nodes','nodes_available','wall_s','budget_s')):
                continue
            if task['gpus'] or o.get('account_ok') is not True or not (
                    0 < o['nodes'] <= o['nodes_available'] and
                    0 < o['wall_s']*o['nodes'] <= o['budget_s']):
                continue
        elif o.get('backend')!='hq':
            continue
        parts=[o.get(k) for k in ('queue_s','transfer_s','runtime_s')]
        if not all(type(v) in (float,int) and isfinite(v) and v>=0 for v in parts) or not parts[2]:
            continue
        if o['backend']=='slurm' and parts[2]>o['wall_s']:
            continue
        feasible.append((sum(parts),o['backend']!='hq',o['target']))
    return min(feasible)[2] if feasible else 'hold'

def handoff(items, offers, now, claim, dispatch):
    """Caller holds the project lock. claim must be atomic across backends.
    Re-read capacity after each reservation; do not re-route an uncertain send.
    """
    seen=set()
    for t in sorted(items,key=lambda x:(x.get('priority_level',2),x['ready_since'],x['work_key'])):
        key=t['work_key']
        if key in seen:continue
        seen.add(key)
        destination=choose(t,offers(t),now())
        if destination in ('hold','reconcile'):
            yield key,destination
            continue
        proof=claim(t,destination)
        if not proof:
            yield key,'reconcile'
            continue
        try:
            receipt=dispatch(t,destination,proof)
        except (OSError,RuntimeError,ValueError):
            receipt=None
        yield key,receipt or 'reconcile'
