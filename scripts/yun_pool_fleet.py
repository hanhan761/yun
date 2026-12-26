"""Yun fleet: HQ retains ownership of job graphs. Slurm only for registered portable legs."""
import argparse, contextlib, hashlib, io, json, os, re, sys, time
from pathlib import Path

def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def slurm_capacity(sample):
    node=sample['slurm_nodes']
    own=sample['own_queue']
    if any(v['exit_code'] or v.get('truncated') for v in (node,own)):
        raise ValueError('Slurm snapshot incomplete')
    used=re.findall(r'GresUsed=gpu:(?:v100:)?(\d+)',node['stdout'])
    if len(used)!=1:raise ValueError('ambiguous GPU allocation')
    allocated=0
    for line in own['stdout'].splitlines():
        fields=line.split('|')
        if len(fields)!=6 or not fields[0].isdigit():raise ValueError('unresolved job array')
        request=re.fullmatch(r'gres:gpu:(?:v100:)?(\d+)',fields[2])
        if fields[2]=='N/A':continue  # CPU-only Slurm job
        if not request:raise ValueError('unresolved allocation')
        allocated+=int(request.group(1))
    return dict(free=max(0,len(sample['gpus'])-int(used[0])),own=allocated)

def choose(offers,sites,cap):
    if not all(v.get('observed') for v in sites.values()):return None
    left=cap-sum(v['own'] for v in sites.values())
    options=[v for v in offers if v['site'] in sites and 0<v['gpus']<=min(left,sites[v['site']]['free'])]
    return min(options,key=lambda o:(o['seconds'],-sites[o['site']]['free'],o['site'])) if options else None

def send_portable(key,offers,sites,claims,submit,cap=2):
    """Called only by the original stage owner, after release and receiver checks."""
    claims=Path(claims);claims.mkdir(exist_ok=True,parents=True)
    identity=hashlib.sha256(key.encode()).hexdigest()
    folder=claims/identity
    if folder.exists():
        result=folder/'receipt.json'
        return json.loads(result.read_bytes()) if result.exists() else {'status':'unknown','do_not_resubmit':True}
    choice=choose(offers,sites,cap)
    if not choice:return {'status':'waiting_for_slurm_capacity'}
    if digest(choice['script'])!=choice['sha256']:raise ValueError('portable script changed')
    try:folder.mkdir()
    except FileExistsError:return {'status':'unknown','do_not_resubmit':True}
    (folder/'request.json').write_text(json.dumps(dict(key=key,choice=choice)))
    result=submit(key,choice)
    if not str(result.get('job_id','')).isdigit() or result.get('target')!=choice['site']:
        raise ValueError('Slurm claim requires reconciliation')
    tmp=folder/'receipt.tmp'
    tmp.write_text(json.dumps(result));tmp.replace(folder/'receipt.json')
    return result

def submit_v100(key,o):
    import yun_v100
    args=['submit',o['site'],o['script'],'--workdir',o['workdir'],'--work-key',key,
          '--gpus',str(o['gpus']),'--cpus',str(o['cpus']),'--mem-gb',str(o['mem_gb']),
          '--time',o['time'],'--confirm-target',o['site']]
    buf=io.StringIO()
    with contextlib.redirect_stdout(buf):rc=yun_v100.main(args)
    if rc:raise RuntimeError('Slurm response uncertain; reconcile before any new claim')
    return json.loads(buf.getvalue())

def install(q,ledger,released,save,report,project=None):
    """Use the project resource callback when available; older exclusive adapters remain serialized. Existing launcher still
    enforces all leases, budget, predecessor evidence and disk checks on admission."""
    advance=q.advance
    cache={}
    def routed(row):
        if (not row.get('hq_job_id') and row.get('registered') and not row.get('hq_submitted')
                and str(row.get('stage','')).startswith('independent')):
            if time.monotonic()-cache.get('at',-1e9)>10:
                records=list(ledger())
                cache.update(at=time.monotonic(),records=records,
                    busy=[x for x in records if x.get('execution_profile')=='native_vm' and not released(x)])
            matching=lambda x:x.get('batch_id')==row['batch_id'] and x.get('experiment_id')==row['id'] and x.get('stage')==row['stage']
            check=getattr(q,'native_capacity',None)
            if check and (row.get('profile')=='native_vm' or row['id'] in q.yun_native_ids):
                if not any(matching(x) for x in cache['records']):
                    state=check(row,cache['busy'])
                    if not state['available']:
                        return dict(status='waiting_for_native_capacity',stage=row['stage'],registered=True,hq_submitted=False,
                            terminal_blocker=False,detail=state,next_action='Recheck CPU/RAM/disk/license and per-work lease automatically')
                try:return advance(row)
                finally:cache.pop('at',None)
            if cache['busy'] and not any(matching(x) for x in cache['records']):
                if row.get('profile')=='native_vm' or row['id'] in q.yun_native_ids:
                    return dict(status='waiting_for_native_capacity',stage=row['stage'],registered=True,
                        hq_submitted=False,terminal_blocker=False,detail={'exclusive_hq':[x.get('hq_job_id') for x in cache['busy']]},
                        next_action='Automatic admission after native lease release, then fresh capacity checks')
        return advance(row)
    q.advance=routed
    refresh=q.refresh_summary
    def summary(state):
        result=refresh(state)
        if time.monotonic()-cache.get('report',-1e9)>10:
            groups={}
            for r in state['rows']:
                if r.get('terminal') or r.get('alias'):continue
                groups.setdefault(r.get('status','unknown'),[]).append(r['id'])
            portal={}
            if project and time.monotonic()-cache.get('portal',-1e9)>60:
                cache['portal']=time.monotonic()
                try:
                    offers=ready_legs(ledger(),project,time.time())
                    portal=dict(at=time.time(),ready=list(offers),results=drain(offers,report.parent/'slurm-claims'))
                except Exception as exc:
                    portal=dict(at=time.time(),error=type(exc).__name__)
                save(report.parent/'slurm-admission.json',portal)
            save(report,dict(at=time.time(),groups=groups,scope='original queue, no acceptance credit'))
            cache['report']=time.monotonic()
        return result
    q.refresh_summary=summary

def queue_pressure(snapshot,host,target,now,max_age):
    """Report eligibility separately from utilization. Never infer work from a GPU sample."""
    age=now-snapshot['observed_at']
    if not 0<=age<=max_age or 'ready_waiting' not in snapshot:
        return dict(state='stale_or_incomplete')
    workers={w['id']:w for w in snapshot['workers'] if w['hostname']==host}
    result={}
    for kind in ('cpu','gpu'):
        is_gpu=kind=='gpu'
        ids={i for i,w in workers.items() if bool(w['gpu'])==is_gpu}
        tag='yun/host/'+kind+'/'+hashlib.sha256(target.encode()).hexdigest()[:16]
        rows=[t for t in snapshot['tasks'] if bool(t['gpus'])==is_gpu]
        assigned=sum(t['state']=='running' and t['worker'] in ids for t in rows)
        waiting=[t for t in rows if t['state']=='waiting']
        ready=[t for t in waiting if t.get('ready')]
        unready=sum(not t.get('ready') and t.get('dependencies') is not None for t in waiting)
        no_target=no_capacity=local=unknown=0
        for task in ready:
            if ids.intersection(task['eligible_workers']):
                local+=1
                continue
            tags={item['resource'] for variant in task['requests'] for item in variant['resources']
                  if item['resource'].startswith('yun/host/'+kind+'/')}
            if not tags:unknown+=1
            elif tag in tags:no_capacity+=1
            else:no_target+=1
        if local:
            reason='matching_backlog' if any(not workers[i]['running'] and
                any(i in t['eligible_workers'] for t in ready) for i in ids) else 'matching_workers_busy'
        elif no_capacity:reason='no_matching_worker_capacity'
        elif unknown or len(waiting)-len(ready)>unready:reason='unknown_contract_or_dependency'
        elif no_target:reason='other_placements_only'
        elif unready:reason='dependencies_pending'
        else:reason='no_waiting_tasks'
        result[kind]=dict(running=assigned,workers=len(ids),ready_local=local,other_placements=no_target,
                          no_capacity=no_capacity,waiting_on_dependencies=unready,reason=reason)
    return result


def intake_status(root,now):
    """Separate work accepted outside HQ from work actually submitted."""
    import json,re,heapq
    pending=[p for p in (root/'pending').iterdir() if re.fullmatch('[0-9a-f]{64}',p.name)]
    def stamp(p):
        try:return p.stat().st_mtime
        except FileNotFoundError:return now
    recent=heapq.nlargest(32,(p for p in (root/'batches').iterdir()
                              if re.fullmatch('[0-9a-f]{64}',p.name)),key=stamp)
    review=[]
    for folder in recent:
        try:report=json.loads((folder/'status.json').read_bytes())
        except FileNotFoundError:continue
        if report['state']=='needs_review':
            review.append(dict(batch=folder.name,indices=[r['index'] for r in report['jobs']
                if r['state']!='submitted']))
    return dict(pending_batches=len(pending),
                oldest_marker_seconds=max([0]+[int(now-stamp(p)) for p in pending]),
                recent_review=review,review_window=len(recent))


def hq_counts(cfg,now):
    """Bounded read of retained HQ history; never infer success from disappearance."""
    import json,subprocess,datetime,re
    def query(*args):
        return json.loads(subprocess.check_output([cfg['hq'],'--server-dir',cfg['client_dir'],
            '--output-mode=json',*args],stderr=subprocess.DEVNULL,timeout=2))
    jobs=query('job','list','--all')
    ids=[]
    total=0
    for job in sorted(jobs,key=lambda j:j['id'],reverse=True):
        if total+job['task_count']>1500 or len(ids)>=800:break
        ids.append(str(job['id']))
        total+=job['task_count']
    if not ids:return None
    tasks=query('task','list',','.join(ids))
    result={}
    for label,seconds in [('5m',300),('30m',1800),('2h',7200),('24h',86400)]:
        counts=dict(finished=0,failed=0,cancelled=0)
        for rows in tasks.values():
            for row in rows:
                stamp=row.get('finished_at')
                if not stamp:continue
                stamp=re.sub(r'(\.\d{6})\d+',r'\1',stamp)
                end=datetime.datetime.fromisoformat(stamp.replace('Z','+00:00')).timestamp()
                state=row['state']
                if 0<=now-end<seconds and state in counts:counts[state]+=1
        result[label]=counts
    return dict(windows=result,retained_jobs=len(tasks),partial=len(tasks)!=len(jobs))


def observe(target,counts=False):
    import shlex,yunctl
    if target not in ('linux-new','workstation'):
        import yun_v100
        if target not in yun_v100.SITES:raise ValueError('unregistered site')
        t=yun_v100.verified_site(target)
        cmd='bash -lc '+shlex.quote(yun_v100.utilization_command(2,1))
        result=yunctl.ssh_run(t,cmd,capture=True)
        if result.returncode:raise RuntimeError('site unavailable')
        return dict(slurm_capacity(json.loads(result.stdout)),observed=True,at=time.time())
    if target not in ('linux-new','workstation'):raise ValueError('unregistered fleet node')
    t=yunctl.verify_target(target)
    import inspect
    code="import hashlib\n"+inspect.getsource(queue_pressure)+inspect.getsource(intake_status)+inspect.getsource(hq_counts)+"\ncounts="+repr(counts)+"\n"+"\ntarget="+repr(target)+"\n"
    code+="""import json,pathlib,time,subprocess
def cpu():
    vals=[int(x) for x in pathlib.Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
    return sum(vals),sum(vals[3:5])
start=cpu()

p=pathlib.Path.home()/'.local/state/yun-hq/jaxfem-elastic-84'
x=json.loads((p/'latest.json').read_bytes())
cfg=json.loads((p/'pool.json').read_bytes())
live=x.get('source')=='hq_live'
s=json.loads(((p/'live-queue.json') if live else pathlib.Path(cfg['snapshot'])).read_bytes())
if live and s['observed_at']!=x['observed_at']:
    x=json.loads((p/'latest.json').read_bytes())
    if s['observed_at']!=x.get('observed_at'):raise RuntimeError('planner observation in progress')
intake=None
if target=='workstation':
    try:intake=intake_status(pathlib.Path(cfg['client_dir']).parent/'yun-handoff',time.time())
    except (OSError,ValueError,KeyError,TypeError):intake={'state':'unavailable'}
results=None
if target=='workstation' and counts:
    try:results=hq_counts(cfg,time.time())
    except Exception:pass
pressure=queue_pressure(s,x['host'],target,time.time(),15 if live else cfg['max_age'])
try:
    units=subprocess.check_output(['systemctl','--user','list-units','--all','--no-legend','--plain',
        'yun*cpu*.service','yun*worker.service','yun-pool-capacity.service','yun-pool-coordination.service','yun-handoff.service','yun-handoff.path','yun-handoff.timer'],
        text=True,timeout=4)
    faults=[line.split()[0] for line in units.splitlines() if len(line.split())>=4 and
            (line.split()[2]=='failed' or line.split()[3]=='auto-restart')]
except (OSError,subprocess.SubprocessError):
    faults=None
time.sleep(1)
end=cpu()
busy=round(100*(1-(end[1]-start[1])/max(1,end[0]-start[0])),1)

gpu=subprocess.check_output(['nvidia-smi','--query-gpu=utilization.gpu,memory.free','--format=csv,noheader,nounits'],text=True)
workers=[w for w in s['workers'] if w['hostname']==x['host']]
ids={w['id'] for w in workers}
running=[t for t in s['tasks'] if t['state']=='running' and t['worker'] in ids]
gpu_ids={w['id'] for w in workers if w['gpu']}
memory=[]
for row in x.get('active',[]):
    try:
        pid=pathlib.Path('/proc')/str(row['pid'])
        if (pid/'comm').read_text().strip()!='hq':continue
        group=next(v[3:] for v in (pid/'cgroup').read_text().splitlines() if v.startswith('0::/'))
        folder=pathlib.Path('/sys/fs/cgroup')/group.lstrip('/')
        if not folder.name.startswith('yun-') or '..' in folder.parts:continue
        def mib(name):return (int((folder/name).read_text())+1048575)//1048576
        memory.append(dict(unit=folder.name,advertised_mib=row['ram'],charged_mib=row.get('charged_mib'),reclaimed_mib=row.get('reclaimed_mib',0),current_mib=mib('memory.current'),
                           peak_mib=mib('memory.peak'),gpu=row['gpu']))
    except (OSError,StopIteration,ValueError):continue
flags=[]
if 'cpu' in pressure and 0<=time.time()-x['at']<=15:
    cpuq=pressure['cpu']
    if busy<40 and (cpuq['ready_local'] or cpuq['no_capacity'] or cpuq['other_placements']):
        if cpuq['other_placements']:flags.append('ready_elsewhere_only' if not (cpuq['ready_local'] or cpuq['no_capacity']) else 'some_missing_placements')
        if any(b['missing_mib'] for b in x.get('blocked',[])):flags.append('memory_budget')
        if any(b['missing_threads'] for b in x.get('blocked',[])):flags.append('cpu_slots')
        if cpuq['ready_local']:flags.append(cpuq['reason'])
    if gpu.strip().split(',')[0].strip()=='0' and pressure['gpu']['running']:
        flags.append('gpu_reserved_zero_sample_check_stage')
reconcile=None
lost_mib=retained_mib=None
try:
    state=json.loads((pathlib.Path.home()/'.local/state/yun-reconcile/summary.json').read_bytes())
    if 0<=time.time()-state['at']<=180:
        reconcile=state['states']
        records=json.loads((pathlib.Path.home()/'.local/state/yun-reconcile/records.json').read_bytes())
        units=set()
        for key,value in reconcile.items():
            if value!='lost_running':continue
            proc=pathlib.Path('/proc')/str(int(records[key]['pid']))
            if (proc/'stat').read_text().rsplit(')',1)[1].split()[19]!=records[key]['ticks']:
                raise ValueError('process changed')
            units.add(pathlib.Path((proc/'cgroup').read_text().strip()).name)
        if units.issubset({w['unit'] for w in memory}):
            lost_mib=sum(w['advertised_mib'] for w in memory if w['unit'] in units)
            retained_mib=lost_mib-sum(w['reclaimed_mib'] for w in memory if w['unit'] in units)
except (OSError,KeyError,TypeError,ValueError):pass
levels={str(i):dict(ready=0,running=0,blocked=0) for i in (1,2,3)}
for item in s['tasks']:
    weight=item.get('priority',0)
    level='1' if weight>=10000 else '2' if weight>=10 else '3'
    levels[level]['running' if item['state']=='running' else 'ready' if item.get('ready') else 'blocked']+=1
proof=None
try:
    meter=json.loads((p/'cpu-proof.json').read_bytes())
    if 0<=time.time()-meter['at']<=20:proof=meter['window']
except (OSError,KeyError,TypeError,ValueError):pass
usage=None
try:
    history=json.loads((p/'usage.json').read_bytes())
    if 0<=time.time()-history['at']<=30:usage=history['windows']
except (OSError,KeyError,TypeError,ValueError):pass
print(json.dumps(dict(hq_results=results,cpu_pool_30m=proof,usage=usage,reconcile=reconcile,lost_worker_mib=lost_mib,lost_retained_mib=retained_mib,ready_seconds=state.get('ready_seconds') if reconcile is not None else None,priority_counts=levels,capacity=x.get('capacity_reason'),slot_peaks_mib=x.get('slot_peaks_mib'),worker_memory=memory,utilization_checks=flags,intake=intake,source=x.get('source','legacy'),expansion_blocked=x.get('blocked',[])[:32],cpu_busy_percent=busy,queue_pressure=pressure,service_faults=faults,state=x['state'],scope=x.get('scope','legacy'),age=int(time.time()-x['at']),
    free_mib=x['free_mib'],gpu=gpu.strip(),gpu_waiting=s['gpu_waiting'],
    ready_gpu_waiting=s.get('ready_gpu_waiting'),snapshot_age=int(time.time()-s['observed_at']),
    local_ready_gpu=sum(1 for t in s['tasks'] if t['gpus'] and t.get('ready')
                        and gpu_ids.intersection(t['eligible_workers'])) if 'ready_waiting' in s else None,
    free_cores=len(x['free_cores']),addable_mib=x['addable_mib'],
    pool_running=[dict(job=t['job'],task=t['task'],gpus=t['gpus']) for t in running],
    assigned=[t['job'] for t in running if t['name'].startswith('jaxfem-')])) )"""
    # Keep the OpenSSH command below the native Windows argument limit.
    import base64,zlib
    payload=base64.b64encode(zlib.compress(code.encode())).decode()
    command="import base64,zlib;exec(zlib.decompress(base64.b64decode("+repr(payload)+")))"
    result=yunctl.ssh_run(t,'python3 -B -c '+shlex.quote(command),capture=True)
    if result.returncode:raise RuntimeError('worker telemetry unavailable')
    return json.loads(result.stdout)

def fleet():
    from concurrent.futures import ThreadPoolExecutor
    def read(site):
        try:return observe(site)
        except Exception as exc:return dict(observed=False,error=type(exc).__name__)
    targets=['linux-new','workstation']
    with ThreadPoolExecutor(4) as pool:return dict(zip(targets,pool.map(read,targets)))

def drain(offers,claims,submit=submit_v100):
    """Only consume offers authorized by an existing HQ receiver and its verified owner."""
    from concurrent.futures import ThreadPoolExecutor
    if not offers:return {}
    try:
        import yun_v100
    except ImportError:
        return {key:dict(status='blocked',reason='optional site adapter not installed') for key in offers}
    sites=list(yun_v100.SITES)
    with ThreadPoolExecutor(2) as pool:samples=dict(zip(sites,pool.map(observe,sites)))
    out={}
    for key,legs in offers.items():
        sent=[]
        def send(k,choice):
            sent.append(choice)
            return submit(k,choice)
        receipt=send_portable(key,legs,samples,claims,send)
        out[key]=receipt
        if sent:
            slot=samples[sent[0]['site']]
            slot['own']+=sent[0]['gpus']
            slot['free']-=sent[0]['gpus']
        if receipt.get('status')=='unknown':break
    return out

if __name__=='__main__':
    print(json.dumps(fleet()))

def ready_legs(records,root,now):
    """Only active HQ intake records with explicit pinned releases may feed Slurm."""
    groups={}
    for rec in records:
        ext=rec.get('external_compute') or {}
        spec=ext.get('fleet_release')
        if not spec or rec.get('lease_released') or rec.get('verified_completion'):continue
        if not rec.get('hq_job_id') or rec.get('state') not in ('submitted','running'):continue
        path=(root/spec['path']).resolve()
        path.relative_to(root.resolve())
        if digest(path)!=spec['sha256']:raise ValueError('fleet registration changed')
        release=json.loads(path.read_bytes())
        for k in ('job_id','hq_job_id','experiment_id','stage','source_snapshot','input_sha256','endnote_task_id'):
            if not rec.get(k) or release[k]!=rec[k]:raise ValueError('receiver identity changed')
        key=ext['work_key']
        if release['work_key']!=key or key in groups:raise ValueError('ambiguous work identity')
        legs=[]
        for leg in release['offers']:
            if leg['site']!=ext['target'] or leg['workdir']!=ext['dir']:continue
            if leg['gpus']!=ext['resources']['gpus'] or leg['cpus']!=ext['resources']['cpus'] or leg['mem_gb']*1024!=ext['resources']['mem_mib']:continue
            if not leg['ready'] or leg['expires']<=now:continue
            script=(path.parent/leg['script']).resolve()
            script.relative_to(path.parent)
            if not re.fullmatch(r'[0-9]+:[0-5][0-9]:[0-5][0-9]',leg['time']):continue
            hours,minutes,seconds=map(int,leg['time'].split(':'))
            if not 0<hours*3600+minutes*60+seconds<=min(ext['single_execution_budget'],release['remaining_seconds']):continue
            legs.append(dict(leg,script=str(script)))
        if legs:groups[key]=legs
    return groups
