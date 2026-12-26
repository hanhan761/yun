"""One-shot reclamation of unused slot surplus. Never reduce the task contract."""
import argparse,json,os,subprocess,time
from pathlib import Path

M=1048576

def require(value):
    if not value:raise ValueError('incomplete finish-only evidence; no release authorized')

def read(*args):
    return subprocess.check_output(args,text=True,timeout=5).strip()

def group_of(proc):
    return Path('/sys/fs/cgroup')/next(l[3:] for l in (proc/'cgroup').read_text().splitlines() if l.startswith('0::/')).lstrip('/')

def attest(r,key,root):
    cfg=r.load(root/'pool.json')
    summary=r.load(r.STORE/'summary.json')
    require(0<=time.time()-summary['at']<=180 and summary['states'][key]=='lost_running')
    old=r.load(r.STORE/'records.json')[key]
    require(old['state']=='lost_running' and r.live(old) and old['target']==cfg['target'])
    proc=Path('/proc')/str(old['pid'])
    group=group_of(proc)
    unit=group.name
    stem=unit.removeprefix('yun-elastic-').removesuffix('.service')
    require(unit=='yun-elastic-'+stem+'.service' and stem.startswith('worker-') and stem[7:].isdigit())
    folder=root/stem
    require(folder.resolve()==folder and (folder/'allocation.json').is_file())
    matches=list(r.inspect_group(group,cfg['target']))
    require(len(matches)==1 and matches[0][0]==key and matches[0][1]['pid']==old['pid'])
    task=json.loads((proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')[-1])
    require(task['gpus']==0 and task['crash_limit']=='never-restart' and task['id']==old['task_id'])
    j,t,i=map(int,key.split('/'))
    data=json.loads(read(cfg['hq'],'--server-dir',cfg['client_dir'],'--output-mode=json','task','list',str(j)))
    row,=[v for v in data[str(j)] if v['id']==t]
    require(row['state']=='failed' and 'lost worker' in row.get('error','').lower())
    info=dict(l.split('=',1) for l in read('systemctl','--user','show',unit,'-p','InvocationID','-p','ControlGroup','-p','ActiveState').splitlines())
    require(info['ActiveState']=='active' and str(group)=='/sys/fs/cgroup'+info['ControlGroup'] and info['InvocationID'])
    log=read('journalctl','--user','_SYSTEMD_INVOCATION_ID='+info['InvocationID'],'-n','20','-o','cat','--no-pager')
    require(log.splitlines()[-1].endswith('Waiting for finishing running tasks'))
    members={int(v) for v in (group/'cgroup.procs').read_text().split()}
    parents={}
    for pid in members:
        p=Path('/proc')/str(pid)
        parents[pid]=int((p/'stat').read_text().rsplit(')',1)[1].split()[1])
    # One HQ process; every other process is an ancestor or descendant of this runner.
    family={old['pid']}
    parent=parents[old['pid']]
    while parent in members:
        require(parent not in family)
        family.add(parent)
        parent=parents[parent]
    children={old['pid']}
    while True:
        more={k for k,v in parents.items() if v in children}-children
        if not more:break
        children.update(more)
    require(family|children==members)
    hq,=[Path('/proc')/str(pid) for pid in family if (Path('/proc')/str(pid)/'comm').read_text().strip()=='hq']
    args=(hq/'cmdline').read_text().split(chr(0))
    require('--on-server-lost=finish-running' in args and '--work-dir='+str(folder) in args)
    ram,=[int(s.split('(')[1].split(')')[0]) for s in args if s.startswith('--resource=mem=sum(')]
    before=int((group/'memory.max').read_text())
    contract=task['mem_mib']
    require(0<contract<ram and before>=M*(ram+cfg['overhead_mib']) and before%M==0)
    limit=before//M-(ram-contract)
    require(int((group/'memory.current').read_text())<limit*M//2)
    require(0<=time.time()-r.load(root/'latest.json')['at']<=20)
    return folder,group,dict(unit=unit,pid=int(hq.name),ticks=(hq/'stat').read_text().rsplit(')',1)[1].split()[19],
        advertised=ram,contract=contract,limit=limit,before=before//M,finish_only=True,key=key,invocation=info['InvocationID'])

def main():
    import fcntl,sys
    sys.path.insert(0,str(Path.home()/'.local/share/yun/reconcile'))
    import yun_reconcile as r
    p=argparse.ArgumentParser()
    p.add_argument('key');p.add_argument('--apply',action='store_true')
    args=p.parse_args()
    root=r.ROOT.resolve()
    with (root/'allocation.lock').open('r') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        folder,group,a=attest(r,args.key,root)
        print(json.dumps(a),flush=True)
        if not args.apply:return
        marker=folder/'finish-only.json'
        require(not marker.exists())
        require(attest(r,args.key,root)[2]==a)
        read('systemctl','--user','set-property','--runtime',a['unit'],'MemoryMax='+str(a['limit'])+'M')
        require(int((group/'memory.max').read_text())==a['limit']*M)
        r.save(marker,a)
        print('verified_mib',a['before']-a['limit'])

if __name__=='__main__':
    os.umask(0o077)
    main()
