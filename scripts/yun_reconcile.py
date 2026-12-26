"""Read-only HQ/process reconciliation. Write only private bounded observations."""
import hashlib, json, os, re, subprocess, time
from pathlib import Path

ROOT = Path.home()/'.local/state/yun-hq/jaxfem-elastic-84'
STORE = Path.home()/'.local/state/yun-reconcile'


def load(path):
    return json.loads(path.read_bytes())


def save(path, value):
    data = json.dumps(value, sort_keys=True, allow_nan=False).encode()
    if path.exists() and path.read_bytes() == data:
        return
    tmp = path.with_suffix('.tmp')
    tmp.write_bytes(data)
    tmp.replace(path)


def matches(record, item):
    return all(str(record.get(k)) == str(item[k]) for k in
               ('hq_job_id','hq_task_id','hq_instance_id','target','task_id','release_sha256'))


def inspect_group(group, target):
    # Only direct Yun runner children within a registered worker cgroup.
    for pid in (group/'cgroup.procs').read_text().split():
        try:
            proc = Path('/proc')/pid
            if (proc/'comm').read_text().strip() != 'python3':
                continue
            args = (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
            if len(args)!=4 or args[1]!=b'-c' or b'YUN_QUEUE_OUTPUT_DIR' not in args[2]:
                continue
            task = json.loads(args[3])
            place = next(p for p in task['placements'] if p['target']==target)
            path = Path(place['output_root'])/task['id']
            if not path.is_absolute() or not task['id'] or task['id'] in ('.','..') or '/' in task['id']:
                continue
            ticks = (proc/'stat').read_text().rsplit(')',1)[1].split()[19]
            for fd in (proc/'fd').iterdir():
                dest = fd.resolve()
                if dest.name!='stdout.log' or dest.parent.parent!=path.resolve():
                    continue
                match = re.fullmatch('job-([0-9]+)-task-([0-9]+)-instance-([0-9]+)',dest.parent.name)
                if not match:
                    continue
                j,t,i = map(int,match.groups())
                item = dict(hq_job_id=j,hq_task_id=t,hq_instance_id=i,target=target,
                            task_id=task['id'],release_sha256=place['release_sha256'],
                            directory=str(dest.parent),contract=task.get('completion'),
                            pid=int(pid),ticks=ticks)
                if matches(load(dest.parent/'execution.json'),item):
                    yield f'{j}/{t}/{i}',item
                break
        except (OSError,ValueError,KeyError,TypeError,StopIteration,IndexError):
            continue


def outcome(item):
    # Recheck the original predicate; never treat exit zero alone as acceptance.
    base = Path(item['directory'])
    r = load(base/'execution.json')
    if not matches(r,item) or r.get('state')!='exited' or r.get('exit_code')!=0:
        return 'review'
    c = item['contract']
    if not c or c.get('kind') not in ('verification','scientific'):
        return 'review'
    p = (base/c['path']).resolve()
    if base not in p.parents or not p.is_file() or p.stat().st_size>4194304:
        return 'review'
    v = load(p)
    for field in c['field'].split('.'):
        v = v[field]
    if v != c['equals'] or isinstance(v,bool)!=isinstance(c['equals'],bool):
        return 'review'
    return 'verification_passed' if c['kind']=='verification' else 'verified_by_contract'


def live(item):
    try:
        stat = (Path('/proc')/str(item['pid'])/'stat').read_text().rsplit(')',1)[1].split()
        return stat[19]==item['ticks'] and stat[0]!='Z'
    except FileNotFoundError:
        return False


def ready_ages(snap):
    path=STORE/'ready.json'
    seen=load(path) if path.exists() else {}
    now=int(snap['observed_at'])
    first={}
    ages={'1':0,'2':0,'3':0}
    for task in snap['tasks']:
        if not task.get('ready') or task['state']!='waiting':continue
        key=str(task['job'])+'/'+str(task['task'])
        first[key]=min(now,seen.get(key,now))
        weight=task.get('priority',0)
        level='1' if weight>=10000 else '2' if weight>=10 else '3'
        ages[level]=max(ages[level],now-first[key])
    save(path,first)
    return ages


def observe():
    cfg = load(ROOT/'pool.json')
    latest = load(ROOT/'latest.json')
    snap = load(ROOT/'live-queue.json')
    if not 0<=time.time()-snap['observed_at']<=30 or latest.get('observed_at')!=snap['observed_at']:
        raise ValueError('stale snapshot')
    old = load(STORE/'records.json') if (STORE/'records.json').exists() else {}
    assigned = {(r['job'],r['task']) for r in snap['tasks'] if r['state']=='running'}
    records = {}
    for key,item in old.items():
        if item['state'] in ('lost_running','uncertain'):
            if live(item):
                records[key]=item
            else:
                try: state=outcome(item)
                except (OSError,ValueError,TypeError,KeyError): state='review'
                records[key]=dict(state=state,ended=int(time.time()))
        else:
            records[key]=item
    for w in latest['active']:
        try:
            proc=Path('/proc')/str(w['pid'])
            line=next(v[3:] for v in (proc/'cgroup').read_text().splitlines() if v.startswith('0::/'))
            group=Path('/sys/fs/cgroup')/line.lstrip('/')
            if not group.name.startswith('yun-') or '..' in group.parts:continue
            for key,item in inspect_group(group,cfg['target']):
                j,t=item['hq_job_id'],item['hq_task_id']
                if (j,t) in assigned:
                    if key in records and records[key].get('pid')==item['pid']:
                        records.pop(key)
                    continue
                if key in records and records[key]['state']=='lost_running':continue
                state='uncertain'
                try:
                    data=subprocess.check_output([cfg['hq'],'--server-dir',cfg['client_dir'],
                        '--output-mode=json','task','list',str(j)],timeout=4,stderr=subprocess.DEVNULL)
                    row=next(r for r in json.loads(data)[str(j)] if r['id']==t)
                    if row['state']=='failed' and 'lost' in str(row.get('error','')).lower():
                        state='lost_running'
                except (subprocess.SubprocessError,OSError,KeyError,ValueError,StopIteration):pass
                records[key]=dict(item,state=state)
        except (FileNotFoundError,StopIteration):continue
    terminal=sorted((k for k,v in records.items() if 'ended' in v),key=lambda k:records[k]['ended'])
    for k in terminal[:-128]:del records[k]
    save(STORE/'records.json',records)
    save(STORE/'summary.json',dict(at=int(time.time()),ready_seconds=ready_ages(snap),states={k:v['state'] for k,v in records.items()}))


if __name__=='__main__':
    os.umask(0o077)
    STORE.mkdir(mode=0o700,parents=True,exist_ok=True)
    observe()
