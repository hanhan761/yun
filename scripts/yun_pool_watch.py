#!/usr/bin/env python3
"""Observe every HQ job and migrate registered legacy workers only when fully idle.
Never resubmit scientific work, stop active tasks, or alter task/solver budgets.
"""
import contextvars
_deadline=contextvars.ContextVar("deadline",default=None)
import re,argparse,hashlib,json,os,pathlib,subprocess,time

def run(argv):
 end=_deadline.get()
 left=12 if end is None else min(12,end-time.monotonic())
 if left<=0:raise subprocess.TimeoutExpired(argv,0)
 r=subprocess.run(argv,capture_output=True,text=True,timeout=left)
 if r.returncode:raise RuntimeError('command failed: '+pathlib.Path(argv[0]).name)
 return r.stdout

def hq(cfg,args):return json.loads(run([cfg['hq'],'--server-dir',cfg['client_dir'],'--output-mode=json']+args))
def resources(worker):
 return {r['name']:len(r['values'])*10000 if r['kind']=='list' else r['size'] for r in worker['configuration']['resources']['resources']}
def fits(request,capacity):
 for row in request['resources']:
  value=row['request'].get('Compact')
  if value is None or capacity.get(row['resource'],0)<value:return False
 return True

def task_definitions(submits,states):
 graph=[row for submit in submits for row in submit.get('graph',[])]
 if all('id' in row for row in graph):return {row['id']:row for row in graph}
 if len(submits)!=1 or any('id' in row for row in graph):return {}
 ids={row['id'] for row in states}
 if ids==set(range(len(graph))):return dict(enumerate(graph))
 # HQ 0.27 omits graph IDs. For sparse tails rely only on identical
 # scheduling fields, never infer a heterogeneous task from its position.
 if len(ids)==len(graph) and graph and all(
    (r.get('resources'),r.get('priority'))==(graph[0].get('resources'),graph[0].get('priority')) for r in graph):
  return {i:graph[0] for i in ids}
 return {}

def dependencies(cfg,job,states):
 # HQ 0.27 omits edges in JSON. Query waiting IDs in batches, not one SSH
 # or HQ process per task. Missing/ambiguous rows never trigger expansion.
 ids=[str(t['id']) for t in states if t['state']=='waiting']
 if len(states)==1:return {states[0]['id']:[]}
 result={}
 for start in range(0,len(ids),128):
  try:
   table=run([cfg['hq'],'--server-dir',cfg['client_dir'],'task','info',
              str(job),','.join(ids[start:start+128])])
  except (RuntimeError,subprocess.TimeoutExpired):continue
  current=None
  for line in table.splitlines():
   cols=[v.strip() for v in line.split('|')]
   if len(cols)!=4:continue
   if cols[1]=='Task ID':current=int(cols[2]) if cols[2].isdigit() else None
   if cols[1]=='Dependencies' and current is not None:
    if re.fullmatch(r'(?:[0-9]+(?:, *[0-9]+)*)?',cols[2]):
     result[current]=[int(x) for x in cols[2].split(',') if x]
    current=None
 return result

def collect(cfg):
 token=_deadline.set(time.monotonic()+10) if cfg.get('active_only') else None
 try:return _collect(cfg)
 finally:
  if token is not None:_deadline.reset(token)

def _collect(cfg):
 started=time.time()
 workers=[w for w in hq(cfg,['worker','list']) if w.get('ended') is None];jobs=hq(cfg,['job','list'] if cfg.get('active_only') else ['job','list','--all']);tasks=[]
 active=[j for j in jobs if j['task_stats']['waiting'] or j['task_stats']['running']]
 info={};rows={}
 for start in range(0,len(active),48):
  ids=[j['id'] for j in active[start:start+48]]
  selector=','.join(map(str,ids))
  block=hq(cfg,['job','info',selector])
  by_id={j['info']['id']:j for j in block}
  states=hq(cfg,['task','list',selector])
  if len(block)!=len(ids) or set(by_id)!=set(ids) or set(states)!=set(map(str,ids)):
   raise RuntimeError('incomplete HQ snapshot')
  info.update(by_id);rows.update(states)
 for job in active:
  details=info[job['id']]
  states=rows[str(job['id'])]
  if len(states)!=details['info']['task_count'] or len({t['id'] for t in states})!=len(states):
   raise RuntimeError('HQ task set changed')
  definitions=task_definitions(details['submits'],states)
  edges=dependencies(cfg,job['id'],states)
  finished={t['id'] for t in states if t['state']=='finished'}
  for task in states:
   if task['state'] not in ('waiting','running'):continue
   definition=definitions.get(task['id']);requests=definition.get('resources',[]) if definition else []
   gpu=any(r['resource']=='gpus/nvidia' for req in requests for r in req['resources'])
   candidates=[w['id'] for w in workers if any(fits(req,resources(w)) for req in requests)]
   deps=edges.get(task['id'])
   ready=task['state']=='waiting' and deps is not None and finished.issuperset(deps)
   tasks.append(dict(ready=ready,dependencies=deps,priority=(definition or {}).get('priority',0),job=job['id'],task=task['id'],name=job['name'],state=task['state'],worker=task.get('worker'),gpus=int(gpu),eligible_workers=candidates,requests=requests))
 if _deadline.get() is not None and time.monotonic()>_deadline.get():raise RuntimeError("HQ snapshot deadline")
 summary=[]
 for w in workers:
  offered=resources(w);assigned=[t for t in tasks if t.get('worker')==w['id']];backlog=[t for t in tasks if t['state']=='waiting' and w['id'] in t['eligible_workers']]
  summary.append(dict(capacity={k:v//10000 for k,v in offered.items()},ready_waiting=sum(t['ready'] for t in backlog),id=w['id'],hostname=w['configuration']['hostname'],gpu=bool(offered.get('gpus/nvidia')),running=len(assigned),eligible_waiting=len(backlog),gpu_waiting=sum(t['gpus'] for t in backlog),state='assigned' if assigned else 'eligible_backlog' if backlog else 'idle_no_matching_backlog'))
 return dict(ready_waiting=sum(t['ready'] for t in tasks),ready_gpu_waiting=sum(t['ready'] and t['gpus'] for t in tasks),observed_at=started,scope='all_jobs_in_shared_coordinator',waiting=sum(t['state']=='waiting' for t in tasks),gpu_waiting=sum(t['state']=='waiting' and t['gpus'] for t in tasks),running=sum(t['state']=='running' for t in tasks),workers=summary,tasks=tasks)

def migrate(cfg,snapshot):
 actions=[]
 if cfg.get('deadline') is not None and time.time()>=cfg['deadline']:return [dict(state='window_closed')]
 for unit in cfg.get('migrations',[]):
  state=subprocess.run(['systemctl','--user','is-active',unit['unit']],capture_output=True,text=True,timeout=5).stdout.strip()
  if state!='active':continue
  candidates=[]
  for w in hq(cfg,['worker','list']):
   cap=resources(w)
   cpus=next((r.get('values') for r in w['configuration']['resources']['resources'] if r['name']=='cpus'),None)
   if w.get('ended') is None and w['configuration']['hostname']==cfg['hostname'] and cap.get(unit['legacy_tag']) and not cap.get(unit['protected_tag']) and cpus==[str(n) for n in unit['cpus']]:candidates.append(w)
  if len(candidates)!=1:continue
  worker=candidates[0];wid=worker['id'];info=hq(cfg,['worker','info',str(wid)])[0]
  counts=(info.get('runtime_info') or {}).get('SingleNodeTasks')
  if counts is None or counts.get('assigned_tasks')!=0 or counts.get('running_tasks')!=0:
   actions.append(dict(unit=unit['unit'],worker=wid,state='waiting_active_tasks'));continue
  if any(t['state']=='waiting' and wid in t['eligible_workers'] for t in snapshot['tasks']):
   actions.append(dict(unit=unit['unit'],worker=wid,state='waiting_legacy_backlog'));continue
  if unit['kind']=='gpu' and run(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader,nounits']).strip():
   actions.append(dict(unit=unit['unit'],worker=wid,state='waiting_cuda'));continue
  for name,expected in unit['installed_sha256'].items():
   if hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest()!=expected:raise RuntimeError('migration release changed')
  # Existing admissions use only class tags, so an idle legacy worker cannot
  # acquire new admitted tasks between this final check and service replacement.
  fresh=hq(cfg,['worker','info',str(wid)])[0]
  counts=(fresh.get('runtime_info') or {}).get('SingleNodeTasks',{})
  if counts.get('assigned_tasks')!=0 or counts.get('running_tasks')!=0:continue
  run(['systemctl','--user','restart',unit['unit']]);actions.append(dict(unit=unit['unit'],worker=wid,state='idle_migration_started'))
 return actions

def main():
 import fcntl
 p=argparse.ArgumentParser();p.add_argument('--config',type=pathlib.Path,required=True);p.add_argument('--check-only',action='store_true');a=p.parse_args();cfg=json.loads(a.config.read_text());out=pathlib.Path(cfg['output']);out.parent.mkdir(parents=True,exist_ok=True)
 with out.with_suffix('.lock').open('a') as guard:
  try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  try:
   snapshot=collect(cfg)
   try:snapshot['migrations']=[] if a.check_only else migrate(cfg,snapshot)
   except Exception as error:snapshot['migration_error']=type(error).__name__
  except Exception as error:snapshot=dict(observed_at=time.time(),scope='all_jobs_in_shared_coordinator',state='observation_unavailable',error=type(error).__name__)
  if not a.check_only:
   tmp=out.with_name(out.name+'.'+str(os.getpid())+'.tmp');tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2));tmp.replace(out)
  print(json.dumps(snapshot,ensure_ascii=False))
if __name__=='__main__':main()
