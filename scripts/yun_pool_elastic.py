"""Yun HQ capacity extension. Never submits, cancels or rewrites a job."""
import argparse, ast, hashlib, json, os, pathlib, subprocess, time
from pathlib import Path

def tag(target):
    return 'yun/host/cpu/'+hashlib.sha256(target.encode()).hexdigest()[:16]

def demand(req):
    if req.get('n_nodes') or req.get('min_time'):
        return None
    vals={r['resource']:r['request'].get('Compact') for r in req['resources']}
    if not all(type(v) is int and v>0 and v%10000==0 for v in vals.values()):
        return None
    return {k:v//10000 for k,v in vals.items()}


def improve_pack(rows, cores, memory, overhead):
    """Keep first fit unless a bounded 1-for-2 exchange strictly improves it."""
    chosen=[]
    spare=[]
    for i,(_,n,ram) in enumerate(rows):
        if n<=cores and ram+overhead<=memory:
            chosen.append(i)
            cores-=n
            memory-=ram+overhead
        else:
            spare.append(i)
    baseline=set(chosen)
    if not chosen or len(spare)<2:
        return baseline,False
    # Only change unlaunched proposals. Keep priority, prefer scarce targets,
    # and require at least one older HQ job to avoid a stream of newcomers
    # displacing a large request. Bound work even on very long queues.
    attempts=0
    for i in reversed(chosen):
        t,n,ram=rows[i]
        if t.get('yielded') or t.get('_protect'):continue
        for pos,j in enumerate(spare[:-1]):
            a,x,m=rows[j]
            for k in spare[pos+1:pos+65]:
                attempts+=1
                if attempts>4096:
                    return baseline,False
                b,y,h=rows[k]
                if not n<=x+y<=cores+n or m+h+overhead>memory+ram:
                    continue
                if min(a['job'],b['job'])>=t['job']:
                    continue
                if not any(q.get('priority',0)>=t.get('priority',0)
                           and len(q['requests'])<=len(t['requests']) for q in (a,b)):
                    continue
                return (baseline-{i})|{j,k},True
    return baseline,False


def calibrated(extra):
    if type(extra) is not int or extra <= 0:
        return 512
    return min(512, max(96, ((2*extra+31)//16)*16))


def signature(cfg):
    import sys
    parts=[cfg['hostname'], cfg['sha256'], sys.version,
           Path('/proc/sys/kernel/random/boot_id').read_text().strip()]
    for name in ('yun_pool_elastic.py','yun_pool_worker.py','yun_pool_watch.py'):
        parts.append(hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest())
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def micro_budget(root,cfg,active):
    # Only a local, matching measurement enables the smaller *new* cgroup.
    profile=root/'micro.json'
    if not profile.is_file() or (root/'micro.disabled').exists() or cfg['overhead_mib']!=512:
        return 512
    try:
        row=json.loads(profile.read_bytes())
        if row['signature']!=signature(cfg) or type(row['samples']) is not int or row['samples']<20:
            return 512
        for worker in active:
            if worker.get('micro_fault'):
                (root/'micro.disabled').touch()
                return 512
        psi={l.split()[0]:dict(p.split('=') for p in l.split()[1:])
             for l in Path('/proc/pressure/memory').read_text().splitlines()}
        if any(float(psi[k][a])!=0 for k in ('some','full') for a in ('avg10','avg60')):
            return 512
        cost=calibrated(row['extra_mib'])
        if row.get('widths')==[1,2,4] and row['samples']>=60:
            return WideCost(cost)
        return cost
    except (OSError,KeyError,TypeError,ValueError,IndexError):
        return 512


class WideCost(int):
    """A profile measured on this boot for all supported worker widths."""

def overhead_for(n,ram,default,micro):
    wide=isinstance(micro,WideCost) and n in (1,2,4) and ram<=2048
    return int(micro) if ram>0 and (wide or n==1 and ram<=1024) else default

def pack_costs(rows,cores,memory,default,micro):
    # Compare against unchanged packing. Never trade away a baseline slot.
    chosen,gain=improve_pack(rows,cores,memory,default)
    costs=[default]*len(rows)
    if micro>=default:
        return chosen,costs,gain
    reduced=[overhead_for(n,ram,default,micro) for _,n,ram in rows]
    free=cores-sum(rows[i][1] for i in chosen)
    spare=memory-sum(rows[i][2]+reduced[i] for i in chosen)
    added=[]
    for i,(_,n,ram) in enumerate(rows):
        if i not in chosen and n<=free and ram+reduced[i]<=spare:
            added.append(i)
            free-=n
            spare-=ram+reduced[i]
    if added:
        chosen.update(added)
        # Give back any unnecessary reduction, largest requests first.
        for i in sorted(chosen,key=lambda i:(-rows[i][2],i)):
            delta=default-reduced[i]
            if spare>=delta:
                spare-=delta
                reduced[i]=default
        costs=reduced
    return chosen,costs,int(gain)+len(added)


def throughput_pack(rows, cores, memory, default, micro, dense=False):
    """Compare feasible packs before launch. One yield per waiting task."""
    base,costs,gain=pack_costs(rows,cores,memory,default,micro)
    if not base or len(rows)-len(base)<(1 if dense else 2) or len(rows)>512:
        return base,costs,gain,set()
    def priority(i):
        return rows[i][0].get('priority',0)
    def score(ids):
        busy=sum(rows[i][1] for i in ids)
        space=-sum(rows[i][2]+costs[i] for i in ids)
        return (busy,len(ids),space) if dense else (len(ids),busy,space)
    # Keep P1 and previous yields. Never pay for extra slots by dropping a
    # priority tier or using fewer CPU threads. Costs stay tied to each row.
    fixed={i for i in base if rows[i][0].get('yielded') or priority(i)>=10000}
    best=base
    for metric in (lambda n,m:m,lambda n,m:m/n,lambda n,m:n):
        left,space=cores,memory
        pick=set()
        for i in sorted(range(len(rows)),key=lambda i:(i not in fixed,-priority(i),metric(*rows[i][1:]),i)):
            _,n,ram=rows[i]
            if n<=left and ram+costs[i]<=space:
                left-=n
                space-=ram+costs[i]
                pick.add(i)
        if len(pick)==len(base):
            # A tie on the compute host must buy more cores without more RAM.
            if not dense or score(pick)[0]<=score(base)[0] or score(pick)[2]<score(base)[2]:
                continue
            if any(len(rows[i][0]['requests'])==1 for i in base-pick):
                continue
        if (not dense and score(pick)[1]<score(base)[1]) or score(pick)<=score(best):
            continue
        removed=sorted(map(priority,base-pick),reverse=True)
        added=sorted(map(priority,pick-base),reverse=True)
        if any(a<b for a,b in zip(added,removed)) or (len(added)<len(removed) and min(added or [-1])<max(removed)):
            continue
        best=pick
    return best,costs,int(gain)+len(best)-len(base),base-best


def localize_slots(slots, free, package=None):
    """Pack wide workers onto the socket with most free physical cores first."""
    if not slots:
        return
    if package is None:
        def package(cpu):
            return int(Path(f'/sys/devices/system/cpu/cpu{cpu}/topology/physical_package_id').read_text())
    groups={}
    try:
        for cpu in sorted(free):
            node=package(cpu)
            if node<0:return
            groups.setdefault(node,[]).append(cpu)
    except (OSError,ValueError,KeyError):
        return
    if len(groups)<2:return
    for slot in sorted(slots,key=lambda s:-len(s['cpus'])):
        need=len(slot['cpus'])
        ids=[]
        while len(ids)<need:
            group=max(groups.values(),key=len)
            count=min(len(group),need-len(ids))
            if not count:raise ValueError('insufficient physical cores')
            ids.extend(group[:count])
            del group[:count]
        slot['cpus']=sorted(ids)


def preferred_order(task,host):
    # Rank equal-priority alternatives oppositely on both hosts. No hard pin:
    # a single available machine can still absorb the entire backlog.
    names=('linux-new','workstation')
    if host not in names or len(task['requests'])!=2:return 0
    options=[demand(req) for req in task['requests']]
    if not all(any(d and d.get(tag(h))==1 for d in options) for h in names):return 0
    return int(names[(task['job']+task['task'])%2]!=host)


def ready_order(snapshot,previous,now):
    # Keep observed wait across a probe outage, never count missing time.
    then=previous.get('observed_at',-100)
    at=snapshot['observed_at']
    if not 0<=now-at<=20 or not 0<=then<=at:return {}
    def identity(t):
        return (t['job'],t['task'],t.get('name'),t.get('requests'),t.get('priority'))
    ready={(t['job'],t['task']):t for t in snapshot['tasks']
           if t.get('ready') and t.get('state')=='waiting'}
    out={}
    for t in previous.get('tasks',[]):
        key=t['job'],t['task']
        if key not in ready or t.get('state')!='waiting' or not t.get('ready'):continue
        start=t.get('ready_since',then)
        if not 0<=start<=then or identity(t)!=identity(ready[key]):continue
        if at-then>20 and not t.get('name'):continue
        out['%s/%s'%key]=start+(at-then if at-then>20 else 0)
    return out

def plan(cfg, snapshot, free, mem, now):
    if not 0 <= now-snapshot['observed_at'] <= cfg['max_age']:
        return {'state':'stale'}
    # Pack ready requests on already advertised resources first. A partially
    # occupied worker may still fit several small tasks. Never debit a worker
    # twice for alternative placements of the same task.
    workers={w['id']:w for w in snapshot['workers']}
    remaining={i:dict(w.get('capacity',{})) for i,w in workers.items()}
    for i,w in workers.items():
        if w['running'] and not remaining[i]:
            remaining.pop(i)
    def consume(t,ids):
        fits=[]
        for i in ids:
            if i not in remaining:
                continue
            cap=remaining[i]
            if not cap:  # legacy snapshots: at most one per idle worker
                del remaining[i]
                return True
            for req in t['requests']:
                d=demand(req)
                if d and all(cap.get(k,0)>=v for k,v in d.items()):
                    fits.append((cap.get('cpus',0)-d.get('cpus',0),
                                 cap.get('mem',0)-d.get('mem',0),i,d))
        if not fits:
            return False
        _,_,i,d=min(fits,key=lambda x:x[:3])
        for k,v in d.items():
            remaining[i][k]-=v
        return True
    for t in snapshot['tasks']:
        if t['state']=='running' and 'worker' in t and not consume(t,[t['worker']]):
            remaining.pop(t['worker'],None)
    retry=None
    rows=[]
    proposals=[]
    blocked=[]
    host=tag(cfg['target'])
    ready=[t for t in snapshot['tasks'] if t['state']=='waiting' and t.get('ready',True)]
    for t in sorted(ready,key=lambda t:(-t.get('priority',0),not t.get('yielded'),len(t['requests']),
            int(t.get('ready_since',0)//60),preferred_order(t,cfg['target']) if cfg.get('_spread') else 0,t['job'])):
        covered=consume(t,t['eligible_workers'])
        if covered:
            # A partial worker can appear to fit indefinitely while HQ cannot
            # dispatch. Offer one extra *worker*, never another job.
            if (not cfg.get('_allow_partial') or retry is not None or
                    now-t.get('ready_since',now)<180 or
                    any(not workers[i]['running'] for i in t['eligible_workers'] if i in workers)):
                continue
        # Shared workers are still constrained by the exact local CPU
        # class/target tag below. Never infer eligibility from a job name.
        if t['gpus'] or (not cfg.get('shared_pool') and not t['name'].startswith(cfg['prefix'])):
            continue
        tags=[host]
        if cfg.get('legacy_cpu') and cfg.get('shared_pool'):
            tags.append(host.replace('/cpu/','/'))
        options=[d for d in map(demand,t['requests']) if d and any(
            set(d)=={key,'cpus','mem'} and d[key]==1 for key in tags)]
        if len(options)!=1:
            continue
        count,ram=options[0]['cpus'],options[0]['mem']
        if '_reserve' in cfg and (t.get('priority',0)>=10000 or (ram>=8192 and now-t.get('ready_since',now)>=1800)):
            t=dict(t,_protect=True,yielded=True)
        if covered:
            if count<=len(free) and ram+cfg['overhead_mib']<=mem:
                retry=(t,count,ram)
            continue
        rows.append((t,count,ram))
    if retry and not any(n<=len(free) and m+cfg['overhead_mib']<=mem for _,n,m in rows):
        rows.append(retry)
    default=cfg['overhead_mib']
    micro=cfg.get('_micro',default)
    deferred=[]
    original_free=free
    dense=cfg.get('_throughput') and cfg['target']=='linux-new' and cfg.get('_compute_first')
    if cfg.get('_throughput'):
        selected,costs,changed,skipped=throughput_pack(rows,len(free),mem,default,micro,dense)
        deferred=[[rows[i][0]['job'],rows[i][0]['task']] for i in sorted(skipped)]
    else:
        selected,costs,changed=pack_costs(rows,len(free),mem,default,micro)
    protected=[]
    if '_reserve' in cfg:
        if cfg.get('_one'):
            selected=set(next(([i] for i,(_,n,r) in enumerate(rows)
                               if r<=4096 and n<=len(free) and r+costs[i]<=mem),[]))
            deferred=[]
        selected,protected=protect_backfill(rows,selected,costs,len(free),mem,cfg['_reserve'],now)
    for i,(t,count,ram) in enumerate(rows):
        if i not in selected:
            continue
        cpus=sorted(free)[:count]
        free=free.difference(cpus)
        mem-=ram+costs[i]
        proposals.append(dict(job=t['job'],task=t['task'],cpus=cpus,ram=ram,overhead_mib=costs[i]))
    for i,(t,count,ram) in enumerate(rows):
        if i not in selected:
            blocked.append(dict(job=t['job'],task=t['task'],cpus=count,mem_mib=ram,
                missing_threads=max(0,count-len(free)),
                missing_mib=max(0,ram+overhead_for(count,ram,default,micro)-mem)))
    if retry and any(s['job']==retry[0]['job'] and s['task']==retry[0]['task'] for s in proposals):
        for s in proposals:
            if s['job']==retry[0]['job'] and s['task']==retry[0]['task']:s['partial_probe']=True
    if dense:localize_slots(proposals,original_free)
    return dict(state='ready' if proposals else 'no_unserved_fit',slots=proposals,blocked=blocked,
                packing_gain=int(changed),deferred=deferred,protected=protected)

def physical(cpu):
    spec=Path(f'/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list').read_text()
    return min(int(group.split('-')[0]) for group in spec.strip().split(','))

def distinct_cores(free,active,identity=physical):
    taken={identity(cpu) for w in active for cpu in w['cores']}
    selected=set()
    for cpu in sorted(free):
        core=identity(cpu)
        if core not in taken:
            selected.add(cpu)
            taken.add(core)
    return selected

def high_water(root,active):
    """Worker lifetime peaks by slot shape, not attributable to a single task."""
    path=root/'slot-peaks.json'
    peaks=json.loads(path.read_bytes()) if path.exists() else {}
    for w in active:
        if w['gpu']:continue
        try:
            proc=Path('/proc')/str(w['pid'])
            line=next(s[3:] for s in (proc/'cgroup').read_text().splitlines() if s.startswith('0::/'))
            group=Path('/sys/fs/cgroup')/line.lstrip('/')
            if not group.name.startswith('yun-elastic-worker-') or '..' in group.parts:continue
            peak=(int((group/'memory.peak').read_text())+1048575)//1048576
            key=f"{len(w['cores'])}:{w['ram']}"
            if peak>peaks.get(key,0):
                peaks.pop(key,None)
                peaks[key]=peak
        except (OSError,StopIteration,ValueError):continue
    peaks=dict(list(peaks.items())[-128:])
    data=json.dumps(peaks).encode()
    if not path.exists() or path.read_bytes()!=data:
        tmp=path.with_suffix('.tmp');tmp.write_bytes(data);tmp.replace(path)
    return peaks

def pad_spare(slots,peaks,mem,overhead):
    # Do not displace another planned task or inflate the RAM advertised to HQ.
    spare=max(0,mem-sum(s['ram']+s.get('overhead_mib',overhead) for s in slots))
    for slot in slots:
        ram=slot['ram']
        peak=peaks.get(f"{len(slot['cpus'])}:{ram}",0)
        pad=min(spare,ram//8,max(0,(peak*11+9)//10-ram-slot.get('overhead_mib',overhead)))
        slot['padding_mib']=pad
        spare-=pad

def committed_growth(limit,group):
    # MemAvailable already excludes resident anonymous pages. File cache
    # is reclaimable; crediting memory.current would count it twice.
    try:
        stats=dict(line.split() for line in (group/'memory.stat').read_text().splitlines())
        anon=int(stats['anon'])//1048576
        return limit-anon if 0<=anon<=limit else limit
    except (KeyError,ValueError,OSError):
        return limit


def retired_charge(group,proc,advertised,overhead,limit):
    """Discount only kernel-enforced, attested, finish-only CPU leases."""
    full=max(advertised+overhead,limit)
    if limit>=advertised+overhead:return full
    try:
        unit=group.name
        stem=unit.removeprefix('yun-elastic-').removesuffix('.service')
        if not stem.startswith('worker-') or not stem[7:].isdigit():return full
        proof=json.loads((Path(__file__).parent/stem/'finish-only.json').read_bytes())
        ticks=(proc/'stat').read_text().rsplit(')',1)[1].split()[19]
        if (proof['unit']==unit and proof['pid']==int(proc.name) and proof['ticks']==ticks
                and proof['advertised']==advertised and proof['limit']==limit
                and 0<proof['contract']<=limit-overhead and proof['finish_only'] is True):
            return limit
    except (OSError,ValueError,TypeError,KeyError,IndexError):pass
    return full

def inventory(cfg):
    free=set(cfg['cores']) & os.sched_getaffinity(0)
    growth=0
    budget=cfg['cpu_pool_mib']
    active=[]
    for f in Path('/proc').glob('[0-9]*/comm'):
        try:
            if f.read_text().strip()!='hq':continue
            args=(f.parent/'cmdline').read_bytes().decode().split(chr(0))
            if not ('worker' in args and 'start' in args):continue
            spec,=[s.split('=',1)[1] for s in args if s.startswith('--cpus=')]
            ids=set(i for group in ast.literal_eval(spec) for i in group)
            ram,=[int(s.split('(')[1].split(')')[0]) for s in args if s.startswith('--resource=mem=sum(')]
            free-=ids
            gpu=any(s.startswith('--resource=gpus/') for s in args)
            fault=False
            charged=ram
            if not gpu:
                budget-=ram
                if cfg.get('lease_root') and any(s.startswith('--idle-timeout=') for s in args):
                    charged=ram+cfg['overhead_mib']
                    extra=None
                    try:
                        line=next(s[3:] for s in (f.parent/'cgroup').read_text().splitlines() if s.startswith('0::/'))
                        group=Path('/sys/fs/cgroup')/line.lstrip('/')
                        if group.name.startswith('yun-elastic-worker-') and '..' not in group.parts:
                            limit=(int((group/'memory.max').read_text())+1048575)//1048576
                            if group.name.startswith('yun-elastic-worker-micro-'):
                                events=dict(line.split() for line in (group/'memory.events').read_text().splitlines())
                                fault=limit<ram+96 or any(int(events[k]) for k in ('max','oom','oom_kill'))
                                charged=max(ram+96,limit)
                            else:
                                charged=retired_charge(group,f.parent,ram,cfg['overhead_mib'],limit)
                            if cfg.get('idle_reserve_mib') and ram>=32768:
                                extra=committed_growth(charged,group)
                    except (OSError,StopIteration,ValueError,KeyError):
                        fault=True
                        charged+=ram//8
                    budget-=charged-ram
                    if cfg.get('idle_reserve_mib') and ram>=32768:
                        growth+=charged if extra is None else extra
            active.append(dict(pid=int(f.parent.name),cores=sorted(ids),ram=ram,gpu=gpu,charged_mib=charged,reclaimed_mib=0 if gpu else max(0,ram+cfg['overhead_mib']-charged) if charged<ram else 0,micro_fault=fault))
        except FileNotFoundError:continue
    avail=int(next(s.split()[1] for s in Path('/proc/meminfo').read_text().splitlines() if s.startswith('MemAvailable:')))//1024
    if cfg.get('lease_root'):
        free=distinct_cores(free,active)
    return free,min(budget,max(0,avail-cfg['reserve_mib']-growth)),active,avail

def pressure_band(psi):
    short,long=[max(float(psi[k][a]) for k in ('some','full')) for a in ('avg10','avg60')]
    if any(not 0<=float(psi[k][a])<=100 for k in ('some','full') for a in ('avg10','avg60')):
        return 'stop'
    if short or long>.10:return 'stop'
    return 'recover' if long else 'clear'


def pressure_sample():
    data={l.split()[0]:dict(p.split('=') for p in l.split()[1:]) for l in
          Path('/proc/pressure/memory').read_text().splitlines()}
    return pressure_band(data),int(data['some']['total'])


def session_load(previous,elapsed):
    """Account for non-HQ sessions. Do not treat an unrestricted mask as a reservation."""
    from math import ceil
    pins=set()
    ticks={}
    for f in Path('/proc').glob('[0-9]*/cgroup'):
        try:
            if f.stat().st_uid!=os.getuid():continue
            group=f.read_text().strip().split('/')[-1]
            if not (group.startswith('session-') and group.endswith('.scope')):continue
            p=f.parent
            stat=(p/'stat').read_text().rsplit(')',1)[1].split()
            if stat[0]=='Z':continue
            allowed=os.sched_getaffinity(int(p.name))
            if 0<len(allowed)<=8:
                pins.update(physical(cpu) for cpu in allowed)
            else:
                ticks[p.name+':'+stat[19]]=int(stat[11])+int(stat[12])
        except (ProcessLookupError,FileNotFoundError,PermissionError):continue
    delta=sum(max(0,v-previous.get(k,v)) for k,v in ticks.items())
    unbound=delta/os.sysconf('SC_CLK_TCK')/elapsed if 0<elapsed<=20 else 0
    return pins,ceil(unbound),ticks


def protect_backfill(rows,selected,costs,free,mem,active,now):
    # Do not rely on guessed walltimes. Preserve a feasible next release.
    chosen=set(selected)
    ranked=lambda i:(-rows[i][0].get('priority',0),rows[i][0].get('ready_since',now),i)
    for j in sorted(set(range(len(rows)))-chosen,key=ranked):
        t,n,ram=rows[j]
        if t.get('priority',0)<10000 and (ram<8192 or now-t.get('ready_since',now)<1800):continue
        need=ram+costs[j]
        possible=[(w['charged_mib'],len(w['cores'])) for w in active
                  if not w['gpu'] and w['charged_mib']+mem>=need and len(w['cores'])+free>=n]
        if not possible:continue
        released,threads=min(possible)
        space,cores=mem+released-need,free+threads-n
        for i in sorted(chosen,key=ranked):
            _,count,size=rows[i]
            if (ranked(i)>ranked(j) and rows[i][0].get('priority',0)<10000
                    and (size+costs[i]>space or count>cores)):
                chosen.remove(i)
            else:
                space-=size+costs[i];cores-=count
        return chosen,[t['job'],t['task']]
    return chosen,[]


def oom_scope(previous, now, count):
    """Only positively attributed GPU-local kills may recover automatically."""
    if not (0 < now-previous <= 20 and count > 0):
        return 'unknown'
    try:
        log=subprocess.run(['journalctl','-k','--since=@%.6f'%previous,
            '--until=@%.6f'%now,'--grep=oom-kill:','--no-pager','-o','json'],
            timeout=2,capture_output=True,text=True,check=True)
        rows=[json.loads(line)['MESSAGE'] for line in log.stdout.splitlines()]
        if len(rows)!=count:return 'unknown'
        gpu='/user.slice/user-%d.slice/user@%d.service/app.slice/yun-fatigue-hq-worker.service'%(os.getuid(),os.getuid())
        groups=[]
        for row in rows:
            if 'constraint=CONSTRAINT_MEMCG,' not in row:return 'system'
            group,=[x[10:] for x in row.split(',') if x.startswith('oom_memcg=')]
            groups.append(group)
        if all(g==gpu for g in groups):return 'gpu'
        return 'cpu' if all('/yun-elastic-worker-' in g for g in groups) else 'unknown'
    except (AttributeError,ValueError,TypeError,KeyError,OSError,subprocess.SubprocessError):
        return 'unknown'


def balanced_tick(root,cfg,snap,free,base,active,avail,now,original,ordinary):
    state=root/'balance-state.json'
    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    old=json.loads(state.read_bytes()) if state.exists() else {}
    if old.get('boot')!=boot:old={}
    dt=now-old.get('at',0)
    fresh=0<dt<=20
    band,stall=pressure_sample()
    oom=int(dict(l.split() for l in Path('/proc/vmstat').read_text().splitlines())['oom_kill'])
    pins,load,ticks=session_load(old.get('ticks',{}),dt)
    safe=sorted(c for c in free if physical(c) not in pins)
    allowed=set(safe[:max(0,len(safe)-load)])
    if not fresh:allowed=set()
    prior=old.get('stall',stall)
    stable=fresh and band!='stop' and 0<=stall-prior<=dt*1000 and old.get('oom')==oom
    streak=old.get('stable',0)+1 if stable else 0
    delta=oom-old.get('oom',oom)
    scope=oom_scope(old.get('at',0),now,delta) if delta else old.get('oom_scope','none')
    failed=old.get('failed',False) or bool(delta and scope!='gpu')
    if failed or delta:streak=0
    test=dict(cfg,_reserve=active,_recover=band=='recover' and streak>=3 and now-old.get('last',0)>=30)
    room=burst_budget(root,test,active,avail,base) if stable and streak>=3 and (band=='clear' or test['_recover']) else base
    if band=='recover' and room>base:
        # At most one new small slot; never displace a normal placement.
        if plan(test,snap,allowed,base,now).get('slots'):room=base
        else:test['_one']=True
    candidate=plan(test,snap,allowed,room,now)
    if candidate.get('state')=='stale':return original,ordinary
    before=original.get('slots',[])
    after=candidate['slots']
    used=set(c for slot in after for c in slot['cpus'])
    if not used<=allowed or len(used)!=sum(len(s['cpus']) for s in after) or sum(s['ram']+s['overhead_mib'] for s in after)>room:
        raise ValueError('unsafe candidate')
    since=old.get('since',now) if fresh else now
    # Count only valid paired sample intervals. Gaps reset the PSI streak,
    # not accumulated evidence. Never activate from pre-upgrade live history.
    coverage=old.get('coverage',0)+(dt if fresh else 0)
    live=(old.get('live',False) or (fresh and coverage>=1800)) and not failed
    stats=dict(memory_proof=test.get('_memory_proof') if stable and streak>=3 else None,oom_scope=scope,mode='rollback' if failed else 'live' if live else 'shadow',band=band,
               stable=streak,external_pins=sorted(pins),external_cores=load,
               protected=candidate.get('protected',[]),candidate_mib=room,
               old_slots=len(before),new_slots=len(after),shadow_seconds=int(coverage))
    result=candidate if live else original
    result['balance']=stats
    # Record only bounded, non-sensitive decision evidence. A proposal is not a start.
    stats['old_threads']=sum(len(s['cpus']) for s in before)
    stats['new_threads']=sum(len(s['cpus']) for s in after)
    current=dict(coverage=coverage,oom_scope=scope,boot=boot,at=now,since=since,live=live,failed=failed,stable=streak,
                 ticks=ticks,stall=stall,oom=oom,last=now if live and test.get('_one') and after else old.get('last',0))
    for k,v in [('seconds',dt if fresh else 0),('extra',max(0,len(after)-len(before))),('held',max(0,len(before)-len(after)))]:
        current[k]=old.get(k,0)+v
    started=old.get('started') or (now if live else 0)
    current['started']=started
    if live:
        ids={(s['job'],s['task']) for s in after}
        ready={(t['job'],t['task']):t for t in snap['tasks'] if t.get('ready')}
        waits=[now-t.get('ready_since',now) for t in ready.values() if t.get('priority',0)>=10000]
        stats['p1_wait_s']=max([0]+[int(v) for v in waits])
        for name,window in [('2h',7200),('24h',86400)]:
            row=current[name]=old.get(name,{})
            if now-started<=window and fresh:
                for key,inc in [('seconds',dt),('proposed',len(ids)),('proposal_gain_core_s',dt*max(0,stats['new_threads']-stats['old_threads'])),('proposal_hold_core_s',dt*max(0,stats['old_threads']-stats['new_threads'])),('p1_wait_s',dt*bool(waits))]:
                    row[key]=row.get(key,0)+inc
    tmp=state.with_suffix('.tmp')
    tmp.write_text(json.dumps(current));tmp.replace(state)
    if live:
        cfg.update(_recover=test['_recover'],_balanced=True)
        return result,room
    if failed:
        guarded=plan(cfg,snap,free,base,now)
        guarded['balance']=stats
        return guarded,base
    return result,ordinary


def burst_room(cfg, base, available, charged, growth, limit):
    # This is an aggregate ceiling on all active CPU cgroups, NOT per tick.
    if (cfg.get('target')!='linux-new' or cfg.get('cpu_pool_mib')!=94208
            or cfg.get('reserve_mib')!=43008 or type(limit)!=int
            or not 0<limit<=12288 or min(available,charged,growth)<0):
        return max(0,base)
    # Keep the entire system/GPU reserve plus non-donor CPU growth and
    # another 2 GiB for drift. Never enlarge an ordinary placement's padding.
    room=min(94208+limit-charged,available-43008-growth-2048)
    return max(0,base,room)


def burst_budget(root,cfg,active,avail,base):
    base=max(0,base)
    if cfg.get('target')!='linux-new' or not (root/'cpu-burst.json').is_file():
        return base
    def group(p):
        line,=[s[3:] for s in (p/'cgroup').read_text().splitlines() if s.startswith('0::/')]
        if '..' in Path(line).parts:raise ValueError()
        return Path('/sys/fs/cgroup')/line.lstrip('/')
    def ticks(p):return (p/'stat').read_text().rsplit(')',1)[1].split()[19]
    try:
        policy=json.loads((root/'cpu-burst.json').read_bytes())
        if policy['boot']!=Path('/proc/sys/kernel/random/boot_id').read_text().strip():return base
        psi={l.split()[0]:dict(p.split('=') for p in l.split()[1:]) for l in
             Path('/proc/pressure/memory').read_text().splitlines()}
        band=pressure_band(psi)
        if band=='stop' or (band=='recover' and not cfg.get('_recover')):return base
        state=Path.home()/'.local/state/yun-reconcile'
        summary=json.loads((state/'summary.json').read_bytes())
        if not 0<=time.time()-summary['at']<=180 or len(policy['leases'])!=2:return base
        donors=set()
        for item in policy['leases']:
            if summary['states'][item['key']]!='lost_running':return base
            runner=Path('/proc')/str(item['runner'])
            solver=Path('/proc')/str(item['solver'])
            g=group(runner)
            if (g!=group(solver) or ticks(runner)!=item['runner_ticks'] or ticks(solver)!=item['solver_ticks']
                    or (solver/'cwd').resolve().name!=item['attempt']
                    or (g/'memory.max').read_text().strip()!=str(25088*1048576)
                    or int((g/'memory.current').read_text())+int((g/'memory.swap.current').read_text())>3072*1048576
                    or any(int(v) for k,v in map(str.split,(g/'memory.events').read_text().splitlines())
                           if k in ('max','oom','oom_kill'))):return base
            donors.add(g)
        if len(donors)!=2:return base
        growth=charged=0
        for worker in active:
            if worker['gpu']:continue
            g=group(Path('/proc')/str(worker['pid']))
            ram=worker['charged_mib']
            if worker.get('micro_fault') or int((g/'memory.max').read_text())!=ram*1048576:return base
            charged+=ram
            if g in donors:donors.remove(g)
            else:growth+=committed_growth(ram,g)
        if donors:return base
        cfg['_memory_proof']=dict(growth_mib=growth,physical_mib=avail-cfg['reserve_mib']-growth-2048,
                                  contract_mib=cfg['cpu_pool_mib']+policy['limit_mib']-charged)
        return burst_room(cfg,base,avail,charged,growth,policy['limit_mib'])
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError):
        return base


def quiet_host():
    # Fail closed on missing telemetry or any recent memory stall.
    try:
        rows={r[0]:dict(v.split('=') for v in r[1:]) for r in
              map(str.split,Path('/proc/pressure/memory').read_text().splitlines())}
        if any(float(rows[k][a])!=0 for k in ('some','full') for a in ('avg10','avg60')):
            return False
        def query(q):
            return subprocess.check_output(['nvidia-smi','--query-'+q,'--format=csv,noheader,nounits'],
                timeout=3,text=True,stderr=subprocess.DEVNULL).strip()
        return not query('compute-apps=pid') and 0<=int(query('gpu=utilization.gpu'))<=5
    except (KeyError,ValueError,IndexError,OSError,subprocess.SubprocessError):
        return False

def idle_reserve(cfg,snap,active,result,avail):
    if not (cfg.get('idle_reserve_mib')==18432 and cfg.get('target')=='workstation'
            and cfg.get('hostname')=='ps' and cfg.get('reserve_mib')==20480
            and cfg.get('overhead_mib')==512 and cfg.get('cpu_pool_mib',0)>=33280
            and len(active)==1 and active[0]['gpu'] and active[0]['ram']==16384
            and not result.get('slots')
            and avail>=18432+33280 and any(b['mem_mib']==32768 and not b['missing_threads']
                for b in result.get('blocked',[]))):
        return False
    # Jobs explicitly restricted to the other GPU cannot consume this reserve.
    def remote_only(t):
        other=tag('linux-new').replace('/cpu/','/gpu/')
        return all(isinstance(req,dict) and any(r.get('resource')==other for r in req.get('resources',[]))
                   for req in t['requests'])
    gpu_tasks=[t for t in snap['tasks'] if t.get('gpus',1)]
    if (any(not t.get('requests') for t in snap['tasks'])
            or sum(t.get('state')=='waiting' for t in gpu_tasks)!=snap.get('gpu_waiting')
            or any(not remote_only(t) for t in gpu_tasks)):
        return False
    return quiet_host()

def tick(path,apply,shared_pool=False):
    import fcntl, socket, yun_pool_watch as watch, yun_pool_worker as worker
    cfg=json.loads(path.read_bytes())
    cfg['shared_pool']=shared_pool
    if socket.gethostname()!=cfg['hostname'] or not cfg['cores'] or not (shared_pool or cfg.get('prefix')):
        raise ValueError('wrong host or missing CPU allocation scope')
    if hashlib.sha256(Path(cfg['hq']).read_bytes()).hexdigest()!=cfg['sha256']:
        raise ValueError('HQ digest mismatch')
    root=path.parent
    with (root/'allocation.lock').open('a') as lock:
        # Timers sharing the allocation lock can fire on the same second.
        # Always resample capacity and HQ after acquisition, never steal a lock.
        deadline=time.monotonic()+8.
        while True:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not apply or time.monotonic()>=deadline:raise
                time.sleep(.2)
        # A cached empty queue must never veto a new burst of work.
        live=shared_pool and apply
        snap=watch.collect(dict(cfg,active_only=True)) if live else json.loads(Path(cfg['snapshot']).read_bytes())
        free,mem,active,avail=inventory(cfg)
        cfg['_micro']=micro_budget(root,cfg,active) if live and cfg.get('lease_root') else cfg['overhead_mib']
        now=time.time()
        if live and cfg.get('lease_root') and not (root/'spread.disabled').exists():
            try:
                previous=json.loads((root/'live-queue.json').read_bytes())
                ages=ready_order(snap,previous,now)
                cfg['_compute_first']=not (root/'compute-first.disabled').exists()
                cfg['_throughput']=not (root/'throughput.disabled').exists()
                owed={(t['job'],t['task']) for t in previous.get('tasks',[])
                      if t.get('yielded') and t.get('state')=='waiting'}
                for t in snap['tasks']:
                    if cfg['_throughput'] and t.get('ready') and (t['job'],t['task']) in owed:
                        t['yielded']=True
                    if t.get('ready'):
                        t['ready_since']=ages.get(str(t['job'])+'/'+str(t['task']),snap['observed_at'])
                cfg['_spread']=True
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
        marker=root/'partial-probe.at'
        if live and cfg['target']=='linux-new' and cfg.get('_throughput') and not (root/'partial.disabled').exists():
            cfg['_allow_partial']=not marker.exists() or now-marker.stat().st_mtime>=180
        base_mem=max(0,mem)
        if live:mem=burst_budget(root,cfg,active,avail,mem)
        result=plan(cfg,snap,free,mem,now)
        if live and cfg['target']=='linux-new' and (root/'balance.enabled').is_file():
            try:
                result,mem=balanced_tick(root,cfg,snap,free,base_mem,active,avail,now,result,mem)
            except (OSError,TypeError,ValueError,KeyError,IndexError,AttributeError,OverflowError):
                result['balance']={'mode':'guard'}
        if live and idle_reserve(cfg,snap,active,result,avail):
            # Re-sample after telemetry. Never borrow for a second worker,
            # a smaller task, or an unknown scheduling class.
            alt=dict(cfg,reserve_mib=cfg['idle_reserve_mib'])
            cores,budget,current,available=inventory(alt)
            candidate=plan(alt,snap,cores,budget,time.time())
            if current==active and [s['ram'] for s in candidate.get('slots',[])]==[32768]:
                cfg,free,mem,avail,result=alt,cores,budget,available,candidate
                result['reserve_mode']='idle_gpu_low_pressure'
                base_mem=mem
        if result.get('slots') and apply and not live:
            # Only act on fresh coordinator evidence; each added worker returns to HQ.
            snap=watch.collect(cfg)
            free,mem,active,avail=inventory(cfg)
            result=plan(cfg,snap,free,mem,time.time())
        if live:
            deferred=set(map(tuple,result.get('deferred',[])))
            for t in snap['tasks']:
                if (t['job'],t['task']) in deferred:t['yielded']=True
            result['source']='hq_live'
            result['observed_at']=snap['observed_at']
            tmp=root/'live-queue.tmp'
            tmp.write_text(json.dumps(snap));tmp.replace(root/'live-queue.json')
        if live and 'cpu_pool_mib' in cfg and 'reserve_mib' in cfg:
            excess=max(0,sum(w.get('charged_mib',w['ram']) for w in active if not w['gpu'])-cfg['cpu_pool_mib'])
            result['capacity_reason']=dict(pool_mib=cfg['cpu_pool_mib'],reserve_mib=cfg['reserve_mib'],
                burst_used_mib=excess,burst_available_mib=max(0,mem-base_mem),
                advertised_cpu_mib=sum(w['ram'] for w in active if not w['gpu']),
                available_after_reserve_mib=avail-cfg['reserve_mib'],
                charged_cpu_mib=sum(w.get('charged_mib',w['ram']) for w in active if not w['gpu']),
                reclaimed_mib=sum(w.get('reclaimed_mib',0) for w in active),
                micro_overhead_mib=cfg['_micro'],blocked_count=len(result.get('blocked',[])))
            if cfg['target']=='linux-new':
                try:
                    sample=json.loads((root/'vm-observed.json').read_bytes())
                    if 0<=now-sample['at']<=180:
                        result['capacity_reason']['guest']=sample['reason']
                except (OSError,ValueError,KeyError,TypeError):pass
        if 'balance' in result:
            result['capacity_reason']['balance']=result['balance']
        result.update(scope='shared_pool' if shared_pool else cfg['prefix'],at=now,host=cfg['hostname'],waiting=snap['waiting'],running=snap['running'],
                      gpu_waiting=snap['gpu_waiting'],active=active,free_mib=avail,addable_mib=mem,
                      free_cores=sorted(free),launched=[])
        if live and cfg.get('lease_root'):
            try:
                peaks=high_water(root,active)
                pad_spare(result.get('slots',[]),peaks,base_mem,cfg['overhead_mib'])
                result['slot_peaks_mib']=peaks
            except (OSError,ValueError,TypeError,AttributeError):
                result['history_unavailable']=True
        if any(s.get('overhead_mib',512)<cfg['overhead_mib'] for s in result.get('slots',[])):
            total=sum(s['ram']+s['overhead_mib']+s.get('padding_mib',0) for s in result['slots'])
            if total>mem or micro_budget(root,cfg,active)!=cfg['_micro']:
                (root/'micro.disabled').touch()
                result.update(state='micro_guard',slots=[])
        if live and mem>base_mem and result.get('slots'):
            total=sum(s['ram']+s['overhead_mib']+s.get('padding_mib',0) for s in result['slots'])
            if total>base_mem:
                cores,budget,current,available=inventory(cfg)
                if (active!=current or free!=cores or total>burst_budget(root,cfg,current,available,budget)
                        or not 0<=time.time()-snap['observed_at']<=cfg['max_age']):
                    result.update(state='burst_guard',slots=[],addable_mib=base_mem)
                    result['capacity_reason']['burst_available_mib']=0
        if cfg.get('_balanced') and result.get('slots'):
            try:
                pins,_,_=session_load({},0)
                if any(physical(c) in pins for slot in result['slots'] for c in slot['cpus']):
                    result.update(state='external_guard',slots=[])
            except (OSError,ValueError,IndexError):
                result.update(state='external_guard',slots=[])
        # One locked inventory, disjoint CPU sets and cumulative RAM budget.
        for slot in result.get('slots',[]) if apply else ():
            if slot.get('partial_probe'):marker.touch()
            ids=','.join(map(str,slot['cpus']))
            overhead=slot.get('overhead_mib',cfg['overhead_mib'])
            small=overhead<cfg['overhead_mib']
            folder=root/(('worker-micro-' if small else 'worker-')+str(time.time_ns()))
            folder.mkdir(mode=0o700)
            args=['--detect-resources=none','--cpus=[['+ids+']]','--resource=mem=sum('+str(slot['ram'])+')',
                  '--resource='+tag(cfg['target'])+'=sum(1000000)',('--idle-timeout=12s' if cfg['target']=='workstation' and result.get('blocked') else '--idle-timeout=30s') if live else '--idle-timeout=120s']
            if live and cfg.get('legacy_cpu'):
                args.append('--resource='+tag(cfg['target']).replace('/cpu/','/')+'=sum(1000000)')
            cmd=worker.command(dict(cfg,worker_args=args,gpu=False,work_dir=str(folder)))
            if cfg.get('lease_root'):
                leases=Path(cfg['lease_root'])
                leases.mkdir(parents=True,exist_ok=True)
                for core in sorted({physical(cpu) for cpu in slot['cpus']}):
                    cmd=['/usr/bin/flock','-n',str(leases/f'physical-core-{core}.lock'),*cmd]
            unit='yun-elastic-'+folder.name
            try:
                subprocess.run(['systemd-run','--user','--quiet','--collect','--unit='+unit,
                            *(['--property=ExecStopPost=/usr/bin/python3 -c "import os,pathlib; os.environ.get(\'SERVICE_RESULT\') == \'success\' or pathlib.Path(os.sys.argv[1]).touch()" '+str(root/'micro.disabled')] if small else []),
                            '--property=MemorySwapMax=0','--property=MemoryMax='+str(slot['ram']+overhead+slot.get('padding_mib',0))+'M',
                            '--property=AllowedCPUs='+ids.replace(',',' '),'/usr/bin/taskset','-c',ids,*cmd],check=True,timeout=15)
            except (OSError,subprocess.SubprocessError) as exc:
                if small:
                    (root/'micro.disabled').touch()
                # Preserve uncertain unit ownership, never reuse its cores here.
                result.setdefault('launch_errors',[]).append(dict(slot,unit=unit,error=type(exc).__name__))
                result['state']='launch_error'
                if small:break
                continue
            result['launched'].append(dict(slot,unit=unit))
            (folder/'allocation.json').write_text(json.dumps(dict(result,slots=[slot],launched=result['launched'][-1:])))
        if apply:
            tmp=root/'latest.tmp'
            tmp.write_text(json.dumps(result));tmp.replace(root/'latest.json')
        return result

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('config',type=Path);p.add_argument('--apply',action='store_true')
    p.add_argument('--shared-pool',action='store_true',help='serve all protected CPU placements on the registered HQ pool')
    a=p.parse_args()
    print(json.dumps(tick(a.config.resolve(),a.apply,a.shared_pool)))
