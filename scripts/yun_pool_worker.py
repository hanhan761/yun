#!/usr/bin/env python3
"""Persistent shared worker admission. Scientific deadlines belong to tasks, not this service."""
import argparse,fcntl,json,pathlib,subprocess,time

def command(cfg):
 args=cfg['worker_args']
 if cfg['gpu']:
  if not any(a.startswith('--resource=yun/host/gpu/') for a in args):raise ValueError('GPU class tag required')
  if any(a.startswith('--resource=yun/host/') and not a.startswith('--resource=yun/host/gpu/') for a in args):raise ValueError('GPU worker must not expose CPU or legacy host tag')
 return [cfg['hq'],'--server-dir',cfg['worker_server_dir'],'worker','start',*args,'--on-server-lost=finish-running','--work-dir='+cfg['work_dir']]
def main():
 p=argparse.ArgumentParser();p.add_argument('--config',type=pathlib.Path,required=True);a=p.parse_args();cfg=json.loads(a.config.read_text());argv=command(cfg)
 lock=pathlib.Path(cfg['lease_lock']);lock.parent.mkdir(parents=True,exist_ok=True)
 with lock.open('a') as lease:
  fcntl.flock(lease,fcntl.LOCK_EX)
  if cfg['gpu']:
   while True:
    r=subprocess.run(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=8)
    if r.returncode:raise RuntimeError('device observation unavailable')
    if not r.stdout.strip():break
    time.sleep(5)
  child=subprocess.Popen(argv);status=pathlib.Path(cfg['status_path']);status.parent.mkdir(parents=True,exist_ok=True);tmp=status.with_suffix('.tmp');tmp.write_text(json.dumps(dict(phase='registered_process',target=cfg['target'],pid=child.pid,updated_at=time.time(),cpus=cfg['cpus'])));tmp.replace(status);raise SystemExit(child.wait())
if __name__=='__main__':main()
