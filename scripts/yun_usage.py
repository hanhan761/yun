"""Read-only host and Yun samples. Separate from the allocation lock."""
import json, sqlite3, subprocess, time
from pathlib import Path

def counters(active):
    values=list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
    groups={}
    for worker in active:
        try:
            proc=Path('/proc')/str(worker['pid'])
            if (proc/'comm').read_text().strip()!='hq':continue
            name=next(v[3:] for v in (proc/'cgroup').read_text().splitlines() if v.startswith('0::/'))
            group=Path('/sys/fs/cgroup')/name.lstrip('/')
            if '..' in group.parts or not group.name.startswith('yun-'):continue
            groups[name]=int(dict(l.split() for l in (group/'cpu.stat').read_text().splitlines())['usage_usec'])
        except (OSError,KeyError,StopIteration,ValueError):continue
    return [sum(values),sum(values[3:5]),groups]

def windows(rows,now):
    out={}
    for name,size in [('5m',300),('30m',1800),('2h',7200),('24h',86400)]:
        data=[r for r in rows if now-size<r[0]<=now]
        if not data:continue
        def mean(index):
            pairs=[(min(r[1],size-now+r[0]),r[index]) for r in data if r[index] is not None]
            if pairs:return round(sum(d*v for d,v in pairs)/sum(d for d,v in pairs),2)
        def seconds(index):
            return round(sum(min(r[1],size-now+r[0]) for r in data if r[index]))
        out[name]=dict(seconds=seconds(1),cpu=mean(2),gpu=mean(3),yun_cores=mean(4),
            gpu_reserved_s=seconds(5),gpu_idle_ready_s=seconds(6),memory_blocked_s=seconds(7),
            gpu_samples=sum(r[3] is not None for r in data))
    return out

def save(path,obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,allow_nan=False))
    tmp.replace(path)

def sample(root):
    def load(name):return json.loads((root/name).read_bytes())
    x=load('latest.json')
    q=load('live-queue.json')
    now=time.time()
    if x['observed_at']!=q['observed_at'] or not 0<=now-q['observed_at']<=20:return
    total,idle,procs=counters(x['active'])
    old=root/'usage-last.json'
    try:before=load(old.name)
    except (OSError,ValueError):before=None
    save(old,[now,total,idle,procs])
    if not before:return
    stamp,prev,wait,groups=before
    dt=now-stamp
    if not (0<dt<=20 and 0<=idle-wait<=total-prev and total>prev):return
    cpu=100*(1-(idle-wait)/(total-prev))
    cores=sum(max(0,procs[k]-groups[k]) for k in procs.keys()&groups.keys())/1e6/dt
    try:
        gpu=int(subprocess.check_output(['nvidia-smi','--query-gpu=utilization.gpu',
            '--format=csv,noheader,nounits'],timeout=1,text=True))
        if not 0<=gpu<=100:gpu=None
    except (OSError,ValueError,subprocess.SubprocessError):gpu=None
    ids={w['id'] for w in q['workers'] if w['hostname']==x['host'] and w['gpu']}
    reserved=any(t['worker'] in ids and t['state']=='running' for t in q['tasks'])
    ready=any(t.get('ready') and ids.intersection(t['eligible_workers']) for t in q['tasks'])
    blocked=any(b['missing_mib'] for b in x.get('blocked',[]))
    with sqlite3.connect(root/'usage.sqlite',timeout=.2) as db:
        db.execute('CREATE TABLE IF NOT EXISTS samples(t REAL PRIMARY KEY,d,c,g,k,r,i,b)')
        db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,?,?)',(now,dt,cpu,gpu,cores,reserved,ready and not reserved,blocked))
        db.execute('DELETE FROM samples WHERE t<=?',(now-86400,))
        latest=db.execute('SELECT * FROM samples WHERE t>?',(now-300,)).fetchall()
        try:previous=load('usage.json')
        except (OSError,ValueError):previous={}
        if not 0<=now-previous.get('rollup_at',0)<60:
            previous=dict(rollup_at=now,windows=windows(db.execute('SELECT * FROM samples').fetchall(),now))
        previous['windows'].update({'5m':windows(latest,now)['5m']})
        previous['at']=now
        save(root/'usage.json',previous)
        start=db.execute('SELECT min(t) FROM samples').fetchone()[0]
        for key,seconds in [('30m',1800),('2h',7200),('24h',86400)]:
            path=root/('usage-first-'+key+'.json')
            if now-start>=seconds-15 and not path.exists():
                save(path,dict(at=now,metrics=windows(db.execute('SELECT * FROM samples').fetchall(),now)[key]))

if __name__=='__main__':
    sample(Path.cwd())
