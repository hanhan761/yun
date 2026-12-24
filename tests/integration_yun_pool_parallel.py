"""Linux isolated integration: four independent HQ probes and one dependency.
Pass the existing elastic pool.json; share only its inventory lock, never its HQ server.
"""
import hashlib, json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_pool_elastic as elastic
import yun_pool_watch as watch

pool=Path(sys.argv[1]).resolve()
cfg=json.loads(pool.read_bytes())
hq=cfg['hq']
assert socket.gethostname()==cfg['hostname']
assert hashlib.sha256(Path(hq).read_bytes()).hexdigest()==cfg['sha256']
session=Path(tempfile.mkdtemp(prefix='isolated-parallel-',dir=pool.parent))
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
time.sleep(2)
p=pathlib.Path(os.environ['YUN_QUEUE_OUTPUT_DIR'])/'probe.json'
p.write_text(json.dumps([start,time.time(),sorted(os.sched_getaffinity(0))]))
""")
release=session/'release.json'
release.write_text(json.dumps(dict(schema_version=1,files={'probe.py':hashlib.sha256(probe.read_bytes()).hexdigest()})))
placements=[dict(target=t,cwd=str(session),argv=[sys.executable,str(probe)],
                 output_root=str(session/'out'),release_manifest=str(release),
                 release_sha256=hashlib.sha256(release.read_bytes()).hexdigest())
            for t in ('sim-other',cfg['target'])]
tasks=[dict(id='probe'+str(i),cpus=1,mem_mib=128,gpus=0,worker_class='cpu',
            placements=[dict(p,argv=p['argv']+[str(i)]) for p in placements],deps=['probe0'] if i==4 else []) for i in range(5)]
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
        assert snapshot['ready_waiting']==4,snapshot['ready_waiting']
        Path(cfg['snapshot']).write_text(json.dumps(snapshot))
        assert not elastic.tick(config,False)['slots']
        # Model a burst arriving after the last empty coordination snapshot.
        Path(cfg['snapshot']).write_text(json.dumps(dict(snapshot,tasks=[],waiting=0)))
        result=elastic.tick(config,True,shared_pool=True)
        assert len(result['launched'])==4,result
        subprocess.run(base+['job','wait','all'],check=True,timeout=25)
        records=[]
        for task in tasks:
            record,=(session/'out'/task['id']).glob('*/probe.json')
            records.append(json.loads(record.read_bytes()))
        overlap=min(r[1] for r in records[:4])-max(r[0] for r in records[:4])
        assert overlap>0 and records[4][0]>=records[0][1],records
        assert len({r[2][0] for r in records[:4] if len(r[2])==1})==4,records
        print(json.dumps(dict(overlap=overlap,records=records,session=str(session))))
    finally:
        if proc.poll() is None:
            subprocess.run(base+['server','stop'],capture_output=True,timeout=5)
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=5)
