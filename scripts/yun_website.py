#!/usr/bin/env python3
"""Bounded project-owned website release coordinator. No shell is used."""
import argparse, fnmatch, hashlib, importlib.util, json, os, pathlib, subprocess, sys, time, uuid

STATE = pathlib.Path(os.environ.get('LOCALAPPDATA', pathlib.Path.home()/'.local'/'share'))/'yun'/'website-releases'
HERE = pathlib.Path(__file__).resolve().parent
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0

class Error(Exception): pass
class Cancelled(Error): pass

def git(root, *args):
    p=subprocess.run(['git','-C',str(root),*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=FLAGS)
    if p.returncode: raise Error('Git query failed; confirm the project and baseline revision')
    return p.stdout

def read_config(root):
    path=root/'.yun-publish.json'
    if not path.is_file(): raise Error('Missing .yun-publish.json; see references/website-publishing.md')
    raw=path.read_bytes(); c=json.loads(raw)
    if c.get('version') != 1 or not c.get('project') or not c.get('target'):
        raise Error('Config requires version=1, project and target')
    for key in ('probe','readiness'):
        if key in c: validate_cmd(c[key], key)
    paths=c.get('paths')
    if not isinstance(paths,dict) or not paths: raise Error('At least one release path is required')
    for name, item in paths.items():
        if not isinstance(item,dict): raise Error('Invalid path configuration')
        for key in ('prepare','activate','verify','rollback'):
            if key in item: validate_cmd(item[key], name+'.'+key)
        if 'activate' not in item: raise Error(name+' requires an activation command')
        if 'patterns' in item and not isinstance(item['patterns'],list): raise Error('patterns must be a list')
    return c,hashlib.sha256(raw).hexdigest()

def validate_cmd(cmd, label):
    if not isinstance(cmd,list) or not cmd or not all(isinstance(x,str) and x and '\x00' not in x for x in cmd):
        raise Error(label+' must be a nonempty argv array')

def fingerprint(root, baseline):
    top=pathlib.Path(os.fsdecode(git(root,'rev-parse','--show-toplevel').strip())).resolve()
    if top != root.resolve(): raise Error('Project path must be the Git repository root')
    resolved=git(root,'rev-parse','--verify',baseline+'^{commit}').decode('ascii').strip()
    if len(resolved) not in (40,64) or any(x not in '0123456789abcdef' for x in resolved): raise Error('Invalid baseline identity')
    names=set(x for x in git(root,'diff','--name-only','-z',resolved,'--').split(b'\0') if x)
    names.update(x for x in git(root,'ls-files','--others','--exclude-standard','-z').split(b'\0') if x)
    h=hashlib.sha256(); paths=[]
    for raw in sorted(names):
        rel=os.fsdecode(raw).replace('\\','/'); p=root/pathlib.Path(rel)
        if any((root/pathlib.Path(*pathlib.Path(rel).parts[:i])).is_symlink() for i in range(1,len(pathlib.Path(rel).parts)+1)):
            raise Error('Changed symlink requires full manual review: '+rel)
        if not p.resolve().is_relative_to(root.resolve()): raise Error('Changed path escapes project root: '+rel)
        h.update(raw+b'\0')
        if p.is_file():
            h.update(b'file\0')
            with p.open('rb') as f:
                for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
        elif p.exists(): raise Error('Changed path is not a regular file: '+rel)
        else: h.update(b'deleted')
        paths.append(rel)
    return paths,h.hexdigest(),resolved

def plan(root, requested_path=None):
    c,ch=read_config(root); baseline=c.get('base_revision','HEAD'); paths,source,resolved=fingerprint(root,baseline)
    candidates=[]
    for name,p in c['paths'].items():
        if c.get('base_revision') and paths and p.get('patterns') and all(any(fnmatch.fnmatchcase(f,pat) for pat in p['patterns']) for f in paths): candidates.append(name)
    selected=candidates[0] if len(candidates)==1 else ('full' if 'full' in c['paths'] else ('heavy' if 'heavy' in c['paths'] else next(iter(c['paths'])) if len(c['paths'])==1 else None))
    if requested_path:
        if requested_path not in c['paths']: raise Error('Unknown release path: '+requested_path)
        selected=requested_path
    if not selected: raise Error('Select a release path with --path')
    return c,{'project':c['project'],'target':c['target'],'baseline':resolved,'baseline_ref':baseline,'head_revision':git(root,'rev-parse','--verify','HEAD^{commit}').decode('ascii').strip(),'changed_files':paths,'path':selected,'source_sha256':source,'config_sha256':ch}

def write_state(path, value):
    value['updated_at']=time.time(); tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(tmp,path)

def command(root, cmd, timeout):
    try:
        p=subprocess.run(cmd,cwd=root,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout,creationflags=FLAGS)
        return p.returncode
    except (OSError,subprocess.TimeoutExpired): return 124

def verify_registered_target(root, name):
    code = "import os,sys; os.environ['PATH']=r'C:\\Program Files\\Git\\usr\\bin'+os.pathsep+os.environ.get('PATH','') if os.name=='nt' else os.environ.get('PATH',''); sys.path.insert(0,sys.argv[1]); import yunctl; t=yunctl.verify_target(sys.argv[2]); yunctl.require_role(t,'server'); sys.exit(yunctl.main(['probe',sys.argv[2]]))"
    if command(root,[sys.executable,'-c',code,str(HERE),name],60):
        raise Error('Registered target identity or probe failed')

def notifier(name,group):
    file=HERE.parent.parent/'endnote'/'scripts'/'endnote.py'
    spec=importlib.util.spec_from_file_location('yun_endnote_client',file); module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    exp=module.Client().experiment(name,group=group); exp.__enter__(); return exp

def event(exp, kind, job=None, statepath=None):
    if not exp: return False
    try:
        if job is None:
            exp.event(kind); return True
        spec=importlib.util.spec_from_file_location('yun_website_notify',HERE/'yun_website_notify.py')
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        outbox=module.Outbox(statepath.parent/'notification-outbox.sqlite')
        accepted=outbox.send(exp.client,job,exp.task['id'],exp.task['task_key'],kind)
        if not accepted: print('endnote event pending; release continues',file=sys.stderr,flush=True)
        return accepted
    except Exception:
        print('endnote event unavailable; release continues',file=sys.stderr,flush=True)
        return False

def execute(root, expected, state, statepath, notify, wait_seconds, interval, queue=None):
    state['worker_pid']=os.getpid(); write_state(statepath,state)
    exp=None; phase='initializing'; started=time.monotonic(); owner=state['id']; claimed=False; queuephase=None
    def update(p):
        nonlocal phase
        state.setdefault('durations',{})[phase]=round(time.monotonic()-started_at[0],3)
        phase=p; started_at[0]=time.monotonic(); state['state']=p; write_state(statepath,state)
    started_at=[started]
    try:
        if notify:
            try:
                exp=notifier((expected['project']+' website release '+state['id'][:8])[:60],expected['project'])
                state['endnote_task_id']=exp.task['id']; write_state(statepath,state); event(exp,'queued',state['id'],statepath)
            except Exception: print('endnote unavailable; release continues without notification',file=sys.stderr,flush=True)
        c,now=plan(root,expected.get('requested_path'))
        if expected.get('requested_path'): now['requested_path']=expected['requested_path']
        verify_registered_target(root,c['target'])
        if now != expected: raise Error('Source or configuration changed after planning')
        update('probing')
        if c.get('probe') and command(root,c['probe'],60): raise Error('Target probe failed')
        p=c['paths'][expected['path']]
        if queue:
            if not queue.begin_build(state['id']):
                if queue.status(state['id'])['phase']=='cancelled': raise Cancelled('Release was cancelled')
                raise Error('Release is no longer queued')
            queuephase='building'; update('prepare'); event(exp,'started',state['id']+'-prepare',statepath)
            rc=command(root,p['prepare'],int(c.get('command_timeout',3600))) if p.get('prepare') else 0
            state['last_exit_code']=rc; write_state(statepath,state)
            if rc: raise Error('prepare failed; inspect project-owned logs and recovery procedure')
            queue.finish_build(state['id'],True); queuephase=None
            event(exp,'queued',state['id']+'-wait',statepath)
        update('queued'); deadline=time.monotonic()+wait_seconds
        if queue:
            while not queue.claim(state['id'],owner):
                phase_now=queue.status(state['id'])['phase']
                if phase_now=='cancelled': raise Cancelled('Release was cancelled')
                if phase_now!='queued' or time.monotonic()>=deadline: raise Error('Queue wait timed out')
                time.sleep(min(interval,max(0,deadline-time.monotonic())))
            claimed=True; queuephase='claimed'
        while True:
            rc=command(root,c['readiness'],60) if c.get('readiness') else 0
            if rc==0: break
            if rc!=75: raise Error('Readiness failed; only exit 75 is retryable')
            if time.monotonic()>=deadline: raise Error('Queue wait timed out')
            time.sleep(min(interval,max(0,deadline-time.monotonic())))
        event(exp,'started',state['id'],statepath)
        if queue:
            queue.transition(state['id'],owner,queuephase,'preparing'); queuephase='preparing'
        for step in (('activate','verify') if queue else ('prepare','activate','verify')):
            if queue:
                nextphase={'prepare':'preparing','activate':'activating','verify':'verifying'}[step]
                queue.transition(state['id'],owner,queuephase,nextphase); queuephase=nextphase
            update(step)
            if step=='activate':
                _,again=plan(root,expected.get('requested_path'))
                if expected.get('requested_path'): again['requested_path']=expected['requested_path']
                if again != expected: raise Error('Source or configuration changed before activation')
            rc=command(root,p[step],int(c.get('command_timeout',3600))) if p.get(step) else 0; state['last_exit_code']=rc; write_state(statepath,state)
            if rc: raise Error(step+' failed; inspect project-owned logs and recovery procedure')
        if queue: queue.transition(state['id'],owner,queuephase,'succeeded'); queuephase='succeeded'
        update('succeeded'); event(exp,'succeeded',state['id'],statepath); return 0
    except BaseException as e:
        if isinstance(e,Cancelled):
            state['error']=str(e); update('cancelled'); event(exp,'cancelled',state['id'],statepath); return 1
        if queue:
            try:
                if queuephase=='building':
                    queue.finish_build(state['id'],False); state['queue_outcome']='failed'
                elif claimed and queuephase not in ('succeeded','failed','uncertain'):
                    outcome='uncertain' if queuephase in ('activating','verifying') else 'failed'
                    queue.transition(state['id'],owner,queuephase,outcome); state['queue_outcome']=outcome
                elif not claimed: queue.cancel(state['id'])
            except Exception: state['queue_outcome']='unconfirmed'
        state['error']=str(e) if isinstance(e,Error) else type(e).__name__
        if state.get('queue_outcome') in ('uncertain','unconfirmed'):
            update('uncertain')
        else:
            update('failed'); event(exp,'failed',state['id'],statepath)
        return 1
    finally:
        if exp:
            exp.stop.set()
            if exp.thread: exp.thread.join(1)

def main():
    ap=argparse.ArgumentParser(description=__doc__); sub=ap.add_subparsers(dest='action',required=True)
    for name in ('plan','deploy','rollback'):
        p=sub.add_parser(name); p.add_argument('project',nargs='?',default='.')
        if name=='deploy':
            p.add_argument('--confirm-target',required=True); p.add_argument('--notify',action='store_true'); p.add_argument('--wait-seconds',type=int,default=172800); p.add_argument('--interval',type=int,default=30); p.add_argument('--background',action='store_true'); p.add_argument('--path',help='Use the requested project release path')
        if name=='rollback': p.add_argument('--confirm-target',required=True); p.add_argument('--path',required=True)
    p=sub.add_parser('status'); p.add_argument('id')
    p=sub.add_parser('inspect'); p.add_argument('site',choices=['fracture','teaching'])
    p=sub.add_parser('queue-status'); p.add_argument('id')
    p=sub.add_parser('queue-cancel'); p.add_argument('id')
    p=sub.add_parser('queue-mark-uncertain'); p.add_argument('id')
    p=sub.add_parser('queue-resolve'); p.add_argument('id'); p.add_argument('--outcome',required=True,choices=['succeeded','failed'])
    args=ap.parse_args()
    if args.action=='inspect':
        spec=importlib.util.spec_from_file_location('yun_website_inspect',HERE/'yun_website_inspect.py')
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        try: print(json.dumps(module.inspect(args.site),ensure_ascii=False,indent=2)); return 0
        except (OSError,RuntimeError,subprocess.TimeoutExpired): raise Error('Read-only project inspection failed')
    if args.action in ('queue-status','queue-cancel','queue-resolve','queue-mark-uncertain'):
        sys.path.insert(0,str(HERE)); from yun_website_queue import Queue
        if len(args.id)!=32 or not all(x in '0123456789abcdef' for x in args.id): raise Error('Invalid release ID')
        path=STATE/'queue.sqlite'
        if not path.is_file(): raise Error('No website queue exists')
        try:
            queue=Queue(path)
            if args.action=='queue-cancel' and not queue.cancel(args.id): raise Error('Only queued releases can be cancelled')
            if args.action=='queue-mark-uncertain' and not queue.mark_uncertain(args.id): raise Error('Only active releases can be marked uncertain')
            if args.action=='queue-resolve' and not queue.resolve(args.id,args.outcome): raise Error('Only uncertain releases can be reconciled')
            current=queue.status(args.id)
            record=STATE/(args.id+'.json')
            if args.action!='queue-status' and record.is_file():
                state=json.loads(record.read_text(encoding='utf-8')); state['state']=current['phase']; state['reconciled']=(args.action=='queue-resolve'); write_state(record,state)
            print(json.dumps(current,ensure_ascii=False,indent=2)); return 0
        except Error: raise
        except Exception: raise Error('Release not found or queue unavailable')
    if args.action=='status':
        if not all(x in '0123456789abcdef' for x in args.id) or len(args.id)!=32: raise Error('Invalid release ID')
        state=json.loads((STATE/(args.id+'.json')).read_text(encoding='utf-8'))
        if state.get('state') not in {'succeeded','failed','cancelled','timed_out','uncertain'}: state['liveness']='unconfirmed; inspect worker and remote job before retry'
        print(json.dumps(state,ensure_ascii=False,indent=2)); return 0
    root=pathlib.Path(args.project).resolve()
    if args.action=='plan': print(json.dumps(plan(root)[1],ensure_ascii=False,indent=2)); return 0
    sys.path.insert(0,str(HERE)); from yun_website_queue import Queue
    c,_=read_config(root)
    if args.confirm_target != c['target']: raise Error('Target mismatch')
    if args.action=='rollback':
        if args.path not in c['paths']: raise Error('Unknown release path')
        if not c['paths'][args.path].get('rollback'): raise Error('This path has no configured rollback command')
        verify_registered_target(root,c['target'])
        if c.get('probe') and command(root,c['probe'],60): raise Error('Target probe failed')
        STATE.mkdir(parents=True,exist_ok=True); queue=Queue(STATE/'queue.sqlite')
        ident=queue.enqueue(c.get('queue_resource',c['target']),{'project':c['project'],'target':c['target'],'path':args.path,'action':'rollback'},172800)
        print(json.dumps({'id':ident,'state':'queued'}),flush=True)
        while not queue.claim(ident,ident):
            if queue.status(ident)['phase']!='queued': raise Error('Rollback queue wait expired')
            time.sleep(30)
        queue.transition(ident,ident,'claimed','preparing'); queue.transition(ident,ident,'preparing','activating')
        rc=command(root,c['paths'][args.path]['rollback'],int(c.get('command_timeout',3600)))
        if rc:
            queue.transition(ident,ident,'activating','uncertain'); return rc
        queue.transition(ident,ident,'activating','verifying')
        rc=command(root,c['paths'][args.path]['verify'],int(c.get('command_timeout',3600))) if c['paths'][args.path].get('verify') else 0
        if rc: queue.transition(ident,ident,'verifying','uncertain'); return rc
        queue.transition(ident,ident,'verifying','succeeded'); return 0
    if not (0<=args.wait_seconds<=172800 and 1<=args.interval<=300): raise Error('Invalid queue bounds')
    c,record=plan(root,args.path)
    if args.path: record['requested_path']=args.path
    STATE.mkdir(parents=True,exist_ok=True); queue=Queue(STATE/'queue.sqlite')
    resource=c.get('queue_resource',c['target'])
    ident=queue.enqueue(resource,{'project':c['project'],'target':c['target'],'path':record['path']},args.wait_seconds)
    f=STATE/(ident+'.json'); state={'id':ident,'state':'queued','plan':record,'created_at':time.time()}; write_state(f,state)
    if args.background:
        cmd=[sys.executable,str(HERE/'yun_website_worker.py'),str(root),str(f),str(args.wait_seconds),str(args.interval),'1' if args.notify else '0']
        try: subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS,start_new_session=(os.name!='nt'))
        except OSError as exc:
            queue.cancel(ident); state['state']='failed'; state['error']=type(exc).__name__; write_state(f,state); raise Error('Unable to start background worker')
        print(json.dumps({'id':ident,'state':'queued'})); return 0
    print(json.dumps({'id':ident,'state':'queued'}),flush=True)
    return execute(root,record,state,f,args.notify,args.wait_seconds,args.interval,queue)

if __name__=='__main__':
    try: sys.exit(main())
    except (Error,OSError,ValueError,json.JSONDecodeError) as exc: print('yun website: '+str(exc),file=sys.stderr); sys.exit(2)
