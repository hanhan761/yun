#!/usr/bin/env python3
"""Read-only inspection of the two registered project release paths."""
import argparse, hashlib, json, os, pathlib, subprocess, sys
HERE=pathlib.Path(__file__).resolve().parent
ROOT=pathlib.Path.home()/'Desktop'
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0
PROJECTS={
 'fracture': {'target':'workstation','local':ROOT/'断裂网站','script':"""set -eu
printf 'current='; readlink -f /opt/fracture-proof/current
printf 'static='; if test -r /opt/fracture-proof/static-active.json; then cat /opt/fracture-proof/static-active.json; else echo missing; fi
printf '\\nservice='; systemctl is-active fracture-proof.service || true
for f in static_activate.py static_artifact.py static_switch.py static_rollback.py; do p=/opt/fracture-proof/current/deploy/$f; if test -f "$p"; then sha256sum "$p"; else echo "missing $p"; fi; done
"""},
 'teaching': {'target':'wenshanzhike-edge','local':ROOT/'ai教改'/'_release'/'model-tiers-current','script':"""set -eu
printf 'revision='; if test -r /opt/wenshanzhike/.deploy-revision; then cat /opt/wenshanzhike/.deploy-revision; else echo missing; fi
printf '\\n'
for f in deploy-edge-only.sh deploy-backend-only.sh deploy-lock.sh; do p=/opt/wenshanzhike/deploy/$f; if test -f "$p"; then sha256sum "$p"; else echo "missing $p"; fi; done
"""}}

def inspect(name):
    info=PROJECTS[name]; env=dict(os.environ)
    if os.name=='nt': env['PATH']=str(pathlib.Path('C:/Program Files/Git/usr/bin'))+os.pathsep+env.get('PATH','')
    def call(args):
        p=subprocess.run([sys.executable,str(HERE/'yunctl.py'),*args],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',timeout=30,creationflags=FLAGS)
        if p.returncode: raise RuntimeError('yun target probe or read-only inspection failed')
        return p.stdout
    probe=call(['probe',info['target']])
    if 'YUN_PROBE_OK' not in probe: raise RuntimeError('target probe did not confirm identity')
    out=call(['exec',info['target'],'--read-only','--','bash','-c',info['script']])
    values={}; hashes={}
    for line in out.splitlines():
        if '=' in line:
            k,v=line.split('=',1); values[k]=v
        elif len(line)>66 and line[64:66]=='  ':
            h,path=line.split('  ',1); hashes[pathlib.PurePosixPath(path).name]=h
    local_hashes={}
    for name_ in hashes:
        p=info['local']/'deploy'/name_
        if p.is_file(): local_hashes[name_]=hashlib.sha256(p.read_bytes()).hexdigest()
    baseline_in_local_git=None
    if name=='teaching' and values.get('revision'):
        revision=values['revision']
        if len(revision)==40 and all(ch in '0123456789abcdef' for ch in revision):
            result=subprocess.run(['git','-C',str(info['local']),'cat-file','-e',revision+'^{commit}'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15,creationflags=FLAGS)
            baseline_in_local_git=(result.returncode==0)
    return {'project':name,'target':info['target'],'probe':'verified','remote':values,'baseline_in_local_git':baseline_in_local_git,'remote_script_sha256':hashes,
            'local_script_sha256':local_hashes,'script_match':{n:local_hashes.get(n)==h for n,h in hashes.items()},
            'activation':'not enabled; inspect full release chain and perform isolated rehearsal'}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('project',choices=sorted(PROJECTS)); a=p.parse_args()
    try: print(json.dumps(inspect(a.project),ensure_ascii=False,indent=2)); return 0
    except (OSError,RuntimeError,subprocess.TimeoutExpired): print('read-only inspection failed',file=sys.stderr); return 1
if __name__=='__main__': sys.exit(main())
