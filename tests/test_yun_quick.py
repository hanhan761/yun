"""Exercise the actual wrapper and queue intake using an isolated fake transport."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
STUB = """
import sys, json, os
from pathlib import Path
from yun_queue import main
class YunError(Exception): pass
def verify_target(t):
    assert t == 'workstation'
    return dict(platform='linux')
def require_role(t, role):
    assert role == 'compute'
def require_protected_confirmation(node,t,confirm):
    assert node == confirm == 'workstation'
def cmd_probe(a):
    print('YUN_PROBE_OK')
    return 0
def cmd_upload(a):
    blob=json.loads(Path(a.local).read_bytes())
    Path('sent').write_text(json.dumps(blob))
    return 0
def cmd_exec(a):
    with open('calls','a') as log: print(a.write,file=log)
    if os.environ.get('LOST'): return 1
    batch=a.remote_command[-2 if a.write else -1]
    if os.environ.get('WRONG'): batch='f'*64
    jobs=[dict(index=i,state='pending') for i in range(len(json.loads(Path('sent').read_bytes())['jobs']))]
    print(json.dumps(dict(batch=batch,state='accepted',jobs=jobs)))
    return 0
if __name__=='__main__':
    assert sys.argv[1]=='queue'
    sys.exit(main(sys.argv[2:]))
"""


class Quick(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.cwd = self.base/'project'/'子 目录'
        self.cwd.mkdir(parents=True)
        for script in ('yun.py','yun_queue.py','yun_quick.py','yun_handoff.py'):
            shutil.copyfile(ROOT/'scripts'/script, self.base/script)
        (self.base/'yunctl.py').write_text(STUB,encoding='utf8')
        self.pool = self.cwd.parent/'.yun-pool.json'
        self.pool.write_text(json.dumps(dict(coordinator='workstation',adapter='/a',
            adapter_sha256='c'*64,hq='/hq',server_dir='/server',spool='/spool')))
        job=json.loads((ROOT/'assets/queue-task.example.json').read_bytes())
        for p in job['tasks'][0]['placements']:
            p['release_sha256']='a'*64
        for i, name in enumerate(('甲 1.json','b.json')):
            job['tasks'][0]['work_key']='mock/test/'+str(i)
            (self.cwd/name).write_text(json.dumps(job),encoding='utf-8-sig')

    def cli(self,*args,code=0,**env):
        r=subprocess.run([sys.executable,'-B','-X','utf8',str(self.base/'yun.py'),*args],
            cwd=self.cwd,env=dict(os.environ,HOME=str(self.base),USERPROFILE=str(self.base),**env),
            capture_output=True,encoding='utf8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.assertEqual(r.returncode,code,r.stderr+r.stdout)
        return r

    def test_check_and_atomic_batch(self):
        files=['甲 1.json','b.json']
        self.assertEqual(json.loads(self.cli('check',*files,'--json').stdout)['tasks'],2)
        self.assertFalse((self.cwd/'sent').exists())
        batch=json.loads(self.cli('submit',*files,'--json').stdout)['batch']
        self.assertEqual(len(json.loads((self.cwd/'sent').read_bytes())['jobs']),2)
        self.assertEqual(json.loads(self.cli('receipt','--json').stdout)['batch'],batch)
        self.assertEqual((self.cwd/'calls').read_text().splitlines(),['True','False'])

    def test_no_partial_or_out_of_scope(self):
        self.cli('submit','b.json','b.json',code=2)
        self.cli('submit','b.json','missing',code=2)
        self.cli('submit',str(ROOT/'assets/queue-task.example.json'),code=2)
        self.pool.write_text(json.dumps(dict(json.loads(self.pool.read_bytes()),allowed_targets=['linux-new'])))
        self.cli('submit','b.json',code=2)
        self.assertFalse((self.cwd/'sent').exists())

    def test_lost_acknowledgement_only_read_back(self):
        r=self.cli('submit','b.json',LOST='1',code=2)
        self.assertIn('yun receipt',r.stderr)
        self.cli('receipt',WRONG='1',code=2)
        self.cli('receipt')
        self.assertEqual((self.cwd/'calls').read_text().splitlines(),['True','False','False'])
        self.cwd=self.base
        self.cli('receipt',code=2)

if __name__=='__main__':
    unittest.main()
