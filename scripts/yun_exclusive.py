"""CPU-only exclusive-node admission; the original producer owns all receipts."""


def efficiency(parent_rows):
    """Use only terminal allocation rows, never job steps or requested cores."""
    if not parent_rows:
        return None
    seen=set()
    used=allocated=0
    for row in parent_rows:
        jid=row['JobIDRaw']
        if not jid.isdigit() or jid in seen or row['State'] not in {
                'COMPLETED','FAILED','CANCELLED','TIMEOUT','OUT_OF_MEMORY','NODE_FAIL'}:
            raise ValueError('not a unique terminal allocation')
        seen.add(jid)
        days,_,clock=row['TotalCPU'].rpartition('-')
        parts=clock.split(':')
        if not 1<=len(parts)<=3:
            raise ValueError('invalid CPU time')
        secs=int(days or 0)*86400+sum(float(x)*60**i for i,x in enumerate(reversed(parts)))
        budget=int(row['CPUTimeRAW'])
        if budget<=0 or not 0<=secs<=budget+1:
            raise ValueError('invalid allocation counters')
        used+=secs
        allocated+=budget
    return used/allocated


def exclusive_wave(items, *, previous_nodes, previous_passed, available_nodes,
                   budget_s, node_mib, setup_s, wall_s):
    """One approved CPU cohort. Return disjoint bins, or [] to keep HQ fallback."""
    if (previous_nodes not in (0,1,2,4,8) or previous_nodes and previous_passed is not True
            or any(type(x) is not int or x<=0 for x in (available_nodes,budget_s,node_mib,wall_s))
            or not 0<=setup_s<wall_s):
        return []
    count=min(8,max(1,previous_nodes*2))
    if count>available_nodes or count*wall_s>budget_s:
        return []
    bins=[[] for _ in range(count)]
    seen=set()
    for t in sorted(items,key=lambda x:(x['priority_level'],x['ready_since'],x['work_key'])):
        key=t['work_key']
        if not key or key in seen:
            return []
        seen.add(key)
        if (t.get('claimed') or t.get('receipt') or t.get('attempted') or t.get('gpus')!=0
                or not all(t.get(k) is True for k in ('ready','qualified','authorized','storage_ok'))
                or not t.get('release') or not t.get('mesh_sha256')
                or type(t['cpus']) is not int or not 1<=t['cpus']<=16
                or type(t['mem_mib']) is not int or t['mem_mib']<=0
                or not 0<t['runtime_s']<=wall_s-setup_s
                or not 0<t['cpu_s']<=t['runtime_s']*t['cpus']):
            continue
        for b in sorted(bins,key=lambda b:sum(i['cpus'] for i in b)):
            if (sum(i['cpus'] for i in b)+t['cpus']<=16
                    and sum(i['mem_mib'] for i in b)+t['mem_mib']<=node_mib):
                b.append(t)
                break
    elapsed=setup_s+max((i['runtime_s'] for b in bins for i in b),default=0)
    if any(not b or sum(i['cpu_s'] for i in b)<.70*16*elapsed for b in bins):
        return []
    return bins
