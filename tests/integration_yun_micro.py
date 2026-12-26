"""Isolated micro calibration: only run with an authorized pool and free capacity."""
import hashlib, json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_pool_elastic as elastic
import yun_pool_watch as watch

width=int(sys.argv[2]) if len(sys.argv)>2 else 1
assert width in (1,2,4)
pool=Path(sys.argv[1]).resolve()
cfg=json.loads(pool.read_bytes())
hq=cfg['hq']
assert socket.gethostname()==cfg['hostname']
assert hashlib.sha256(Path(hq).read_bytes()).hexdigest()==cfg['sha256']
session=Path(tempfile.mkdtemp(prefix='isolated-micro-',dir=pool.parent))
os.link(pool.parent/'allocation.lock',session/'allocation.lock')
server=session/'server'
base=[hq,'--server-dir',str(server)]
cfg.update(client_dir=str(server),worker_server_dir=str(server),prefix='unrelated-',
           snapshot=str(session/'snapshot.json'))
config=session/'pool.json'
config.write_text(json.dumps(cfg))
probe=session/'probe.py'
probe.write_text("""import json,os,time,pathlib
start=time.time()
data=bytearray(64*1048576)
g=pathlib.Path('/sys/fs/cgroup')/pathlib.Path('/proc/self/cgroup').read_text().split('::/')[-1].strip()
time.sleep(.06)
peak=int((g/'memory.peak').read_text())
assert not any(int(v) for k,v in (l.split() for l in (g/'memory.events').read_text().splitlines()) if k in ('max','oom','oom_kill'))
p=pathlib.Path(os.environ['YUN_QUEUE_OUTPUT_DIR'])/'probe.json'
p.write_text(json.dumps([start,time.time(),peak,sorted(os.sched_getaffinity(0))]))
""")
release=session/'release.json'
release.write_text(json.dumps(dict(schema_version=1,files={'probe.py':hashlib.sha256(probe.read_bytes()).hexdigest()})))
placements=[dict(target=t,cwd=str(session),argv=[sys.executable,str(probe)],
                 output_root=str(session/'out'),release_manifest=str(release),
                 release_sha256=hashlib.sha256(release.read_bytes()).hexdigest())
            for t in ('sim-other',cfg['target'])]
tasks=[dict(id='probe'+str(i),cpus=width,mem_mib=96,gpus=0,worker_class='cpu',
            placements=[dict(p,argv=p['argv']+[str(i)]) for p in placements],deps=['probe'+str(i-1)] if i else []) for i in range(20)]
manifest=session/'tasks.json'
manifest.write_text(json.dumps(dict(schema_version=1,name='isolated-wave',tasks=tasks)))
with (session/'server.log').open('w') as log:
    proc=subprocess.Popen(base+['server','start','--host=127.0.0.1'],stdout=log,stderr=log)
    try:
        for _ in range(60):
            if proc.poll() is not None:raise RuntimeError('private HQ failed')
            if subprocess.run(base+['server','info'],capture_output=True,timeout=3).returncode==0:break
            time.sleep(.1)
        else:raise RuntimeError('private HQ unavailable')
        subprocess.run([sys.executable,'-B',str(Path(elastic.__file__).with_name('yun_queue.py')),
                        'submit',str(manifest),'--hq',hq,'--server-dir',str(server)],check=True,timeout=15)
        snapshot=watch.collect(cfg)
        assert snapshot['ready_waiting']==1
        result=elastic.tick(config,True,shared_pool=True)
        if len(result['launched'])!=1:
            raise RuntimeError('no safe isolated slot')
        subprocess.run(base+['job','wait','all'],check=True,timeout=40)
        rows=[]
        for task in tasks:
            record,=(session/'out'/task['id']).glob('*/probe.json')
            assert json.loads(record.with_name('execution.json').read_bytes())['exit_code']==0
            rows.append(json.loads(record.read_bytes()))
        assert all(len(r[3])==width for r in rows)
        assert all(a[1]<=b[0] for a,b in zip(rows,rows[1:]))
        peak=max(r[2] for r in rows)
        extra=(peak+1048575)//1048576-64
        assert extra>0
        print(json.dumps(dict(width=width,samples=len(rows),peak_bytes=peak,extra_mib=extra,session=str(session))))
    finally:
        if proc.poll() is None:
            subprocess.run(base+['server','stop'],capture_output=True,timeout=5)
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=5)
