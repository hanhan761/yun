"""Independent CPU pool accounting: no HQ queries, no GPU worker credit."""
import json, time, socket
from pathlib import Path

def report(rows, now, n, goal, size=1800):
    covered=busy=0.
    for stamp,dt,cores in rows:
        span=max(0,min(dt,stamp-now+size))
        covered+=span
        busy+=span*min(n,max(0,cores))
    value=busy/max(covered,1)/n*100
    return dict(cores=n,goal=goal,seconds=int(covered),busy=round(value,2),
                passed=covered>=size*.95 and busy>=size*n*goal/100)

def sample(root):
    cfg=json.loads((root/'pool.json').read_bytes())
    assert socket.gethostname()==cfg['hostname']
    cores=set(cfg['cores'])
    n,goal={'linux-new':(38,85),'workstation':(8,65)}[cfg['target']]
    assert len(cores)==n
    group=Path('/sys/fs/cgroup')/Path('/proc/self/cgroup').read_text().strip().split('::/')[-1]
    data={}
    for p in group.parent.glob('yun-elastic-worker-*.service'):
        try:
            # Private calibration servers create folders in their own roots.
            folder=root/p.name[len('yun-elastic-'):-len('.service')]
            if not folder.is_dir() or folder.is_symlink():continue
            key=str(p.stat().st_ino)+p.name
            data[key]=int(dict(l.split() for l in (p/'cpu.stat').read_text().splitlines())['usage_usec'])
        except FileNotFoundError:continue
    now=time.time()
    f=root/'cpu-proof.json'
    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    old=json.loads(f.read_bytes()) if f.exists() else {}
    dt=now-old.get('at',0)
    rows=[]
    if old.get('production_only') and old.get('boot')==boot and dt>0:
        rows=[r for r in old['rows'] if r[0]>now-1800]
        if dt<=20:
            used=sum(max(0,data[k]-old['data'][k]) for k in data.keys()&old['data'].keys())
            rows.append([now,dt,used/1e6/dt])
    out=dict(production_only=True,boot=boot,at=now,rows=rows,data=data,window=report(rows,now,n,goal),recent=report(rows,now,n,goal,300))
    tmp=f.with_suffix('.new')
    tmp.write_text(json.dumps(out))
    tmp.replace(f)

if __name__=='__main__':sample(Path.cwd())
