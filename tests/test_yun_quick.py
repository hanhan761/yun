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
import sys, json, os, hashlib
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
    jobs=[dict(index=i,state='pending',original_manifest_sha256=hashlib.sha256(json.dumps(j,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()) for i,j in enumerate(json.loads(Path('sent').read_bytes())['jobs'])]
    if os.environ.get('HQ')=='1':
        jobs[0].update(state='submitted',hq_job_id=18)
    print(json.dumps(dict(batch=batch,state='submitted' if jobs[0].get('hq_job_id') else 'accepted',jobs=jobs)))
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
            job['tasks'][0]['id']='case'+str(i)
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

    def test_priority_reaches_original_intake(self):
        self.cli('submit','b.json','--priority','0',code=2)
        self.assertFalse((self.cwd/'sent').exists())
        self.cli('submit','b.json','--priority','1')
        spec=json.loads((self.cwd/'sent').read_bytes())['jobs'][0]
        self.assertEqual(spec['tasks'][0]['priority'],10000)
        self.assertNotIn('priority_level',spec['tasks'][0])

    def test_priority_order_and_legacy(self):
        sys.path.insert(0,str(ROOT/'scripts'))
        try:
            import yun_queue as queue
            import yun_pool_elastic as elastic
        finally:
            sys.path.pop(0)
        spec=json.loads((self.cwd/'b.json').read_bytes())
        src=spec['tasks'][0];src.pop('priority',None)
        self.assertEqual(queue.validate(spec)['tasks'][0]['priority'],10)
        tasks=[dict(src,id='p'+str(i),priority_level=i) for i in (3,2,1)]
        graph=dict(spec,tasks=tasks)
        import re
        self.assertEqual(re.findall(r'^priority = (\d+)$',queue.compile_job(graph),re.M),['0','10','10000'])
        self.assertEqual(tasks[0]['priority_level'],3)
        output=self.cwd/'compiled.toml'
        self.assertEqual(queue.main(['compile',str(self.cwd/'b.json'),'--output',str(output),'--priority','1']),0)
        self.assertIn('priority = 10000',output.read_text(encoding='utf-8'))
        for invalid in [0,4,True,1.5,'1',None]:
            with self.assertRaises(ValueError):queue.validate(dict(spec,tasks=[dict(src,priority_level=invalid)]))
        with self.assertRaises(ValueError):queue.validate(dict(spec,tasks=[dict(src,priority_level=1,priority=10)]))
        self.assertEqual(queue.validate(dict(spec,tasks=[dict(src,priority=900)]))['tasks'][0]['priority'],900)
        ready=[]
        for i in (3,2,1):
            demand={elastic.tag('workstation'):1,'cpus':2,'mem':8192}
            req=dict(resources=[dict(resource=k,request=dict(Compact=v*10000)) for k,v in demand.items()])
            ready.append(dict(job=i,task=0,requests=[req],eligible_workers=[],name='test',
                              priority=queue.PRIORITY_WEIGHTS[i],state='waiting',ready=True,gpus=0))
        def first():
            cfg=dict(target='workstation',max_age=10,shared_pool=True,overhead_mib=512)
            return elastic.plan(cfg,dict(observed_at=0,workers=[],tasks=ready),{0,1},9000,1)['slots'][0]['job']
        for task in reversed(ready):
            self.assertEqual(first(),task['job'])
            task['ready']=False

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


    def plan(self, value):
        (self.cwd.parent/'.yun-run.json').write_text(json.dumps(value),encoding='utf-8-sig')

    def test_run_from_child_and_plan_strictness(self):
        self.cli('run',code=2)
        for manifests in [[],['../yun.py'],['b.json'],['子 目录/b.json','子 目录/b.json']]:
            self.plan(dict(mode='pool',manifests=manifests))
            self.cli('run',code=2)
        self.plan(dict(mode='producer'))
        self.cli('submit','b.json',code=2)
        self.cli('run',code=2)
        self.plan(dict(mode='pool',manifests=['子 目录/甲 1.json','子 目录/b.json']))
        self.assertTrue(json.loads(self.cli('check','--json').stdout)['local_ready'])
        self.assertFalse((self.cwd/'sent').exists())
        self.cli('run','--priority','3')
        jobs=json.loads((self.cwd/'sent').read_bytes())['jobs']
        self.assertEqual([j['tasks'][0]['priority'] for j in jobs],[0,0])
        self.assertEqual((self.cwd/'calls').read_text().splitlines(),['True'])

    def test_template_defaults_and_mixed(self):
        d=json.loads((self.cwd/'b.json').read_bytes())['tasks'][0]
        for k in ['work_key','id','priority']:d.pop(k)
        rows=[dict(id='a',work_key='mock/unit/a',args=['a 1'],priority_level=1),
              dict(id='b',work_key='mock/unit/b',deps=['a'],args=['b'])]
        self.plan(dict(mode='pool',name='example',defaults=d,tasks=rows))
        self.cli('run')
        tasks=json.loads((self.cwd/'sent').read_bytes())['jobs'][0]['tasks']
        self.assertEqual([t['priority'] for t in tasks],[10000,10])
        self.assertEqual(tasks[1]['deps'],['a'])
        self.assertEqual([t['placements'][0]['argv'][-1] for t in tasks],['a 1','b'])
        self.assertEqual(tasks[0]['completion'],d['completion'])
        rows[0]['work_key']=rows[1]['work_key']
        self.plan(dict(mode='pool',name='example',defaults=d,tasks=rows))
        self.cli('check',code=2)
        self.assertEqual((self.cwd/'calls').read_text().splitlines(),['True'])

    def test_placeholder_is_not_ready(self):
        result=self.cli('check',str(ROOT/'assets/queue-task.example.json'),'--json',code=2)
        self.assertFalse(json.loads(result.stdout)['local_ready'])
        self.assertFalse((self.cwd/'calls').exists())

    def test_work_key_lookup_and_lost_ack(self):
        a=json.loads(self.cli('submit','甲 1.json','--json').stdout)['batch']
        self.cli('submit','b.json',LOST='1',code=2)
        history=json.loads(self.cli('receipt','--history','--json').stdout)
        self.assertEqual(len(history),2)
        self.assertEqual(json.loads(self.cli('receipt','--work-key','mock/test/0','--json').stdout)['batch'],a)
        self.cli('receipt','--work-key','missing',code=2)
        self.cli('receipt','--history',a,code=2)
        self.assertEqual((self.cwd/'calls').read_text().splitlines(),['True','True','False'])
        self.cli('submit','甲 1.json','--priority','1')
        self.cli('receipt','--work-key','mock/test/0',code=2)
        self.assertEqual(len(json.loads(self.cli('receipt','--history','--work-key','mock/test/0','--json').stdout)),2)

    def test_endnote_snapshot(self):
        self.cli('submit','b.json')
        evidence=self.cwd/'snapshot.json'
        def check(level=2,current=0,code=0):
            evidence.write_text(json.dumps(dict(metrics=dict(hq_job_id=18,yun_priority=level,hq_task_id=0),
                 assessment=dict(progress=dict(current=current,total=2,unit='cases',sampled_at=123)))))
            return self.cli('receipt','--endnote',str(evidence),'--json',HQ='1',code=code)
        self.assertEqual(json.loads(check().stdout)['binding']['progress_fields'],'present')
        check(level=1,code=2)
        check(current=3,code=3)
        self.cli('receipt','--endnote',str(evidence),code=2)
        self.assertEqual((self.cwd/'calls').read_text().splitlines().count('True'),1)

    def test_gpu_reason_and_admission(self):
        (self.base/'yun_pool_fleet.py').write_text("""
def observe(host):
    cpu=dict(running=0,ready_local=0,no_capacity=0,other_placements=0,reason='no_waiting_tasks',waiting_on_dependencies=0)
    gpu=dict(cpu,reason='no_matching_worker_capacity',no_capacity=2)
    return dict(age=0,cpu_busy_percent=0,gpu='0,0',gpu_waiting=2,queue_pressure=dict(cpu=cpu,gpu=gpu),
                intake=dict(pending_batches=3,oldest_marker_seconds=89,recent_review=[{}]))
""")
        result=self.cli('status').stdout
        self.assertIn('GPU 2 项无匹配容量',result)
        self.assertIn('待准入 3 批',result)
        self.assertIn('近期需对账 1 批',result)
        self.assertEqual(json.loads(self.cli('status','--json').stdout)['workstation']['gpu_waiting'],2)


    def test_register_once_never_overwrites_or_sends(self):
        plan = self.cwd.parent/'.yun-run.json'
        self.cli('check','--save',code=2)
        self.cli('check','b.json','--save','--priority','1',code=2)
        self.cli('check',str(ROOT/'assets/queue-task.example.json'),'--save',code=2)
        outside=self.base/'outside.json'
        shutil.copyfile(self.cwd/'b.json',outside)
        self.cli('check',str(outside),'--save',code=2)
        self.assertFalse(plan.exists())
        self.assertTrue(json.loads(self.cli('check','甲 1.json','b.json','--save','--json').stdout)['registered'])
        original=plan.read_bytes()
        self.assertEqual(json.loads(original)['manifests'],['子 目录/甲 1.json','子 目录/b.json'])
        self.cli('check','b.json','--save',code=2)
        self.assertEqual(original,plan.read_bytes())
        self.assertFalse((self.cwd/'sent').exists())
        self.cwd=self.cwd.parent
        self.cli('run')
        self.assertEqual(len(json.loads((self.cwd/'sent').read_bytes())['jobs']),2)
        self.cli('run')
        self.assertEqual((self.cwd/'calls').read_text().splitlines(),['True','False'])

    def test_collision_and_bad_ack(self):
        import importlib.util
        sys.path.insert(0,str(ROOT/'scripts'))
        try:
            import yun_quick as q
            item=json.loads((self.cwd/'b.json').read_bytes())
            other=json.loads(json.dumps(item))
            other['tasks'][0]['work_key']='example/other'
            with self.assertRaises(ValueError):q.prepare([item,other])
            batch='a'*64
            row=dict(index=0,original_manifest_sha256='b'*64,state='submitted')
            report=dict(batch=batch,state='submitted',jobs=[row])
            self.assertFalse(q.valid_report(report,batch))
            row.update(hq_job_id=42)
            self.assertTrue(q.valid_report(report,batch))
            self.assertFalse(q.valid_report(report,batch,[b'wrong']))
            row.update(state='pending')
            self.assertFalse(q.valid_report(report,batch))
        finally:sys.path.pop(0)

    def test_concurrent_agents_lost_replies_are_both_indexed(self):
        from concurrent.futures import ThreadPoolExecutor
        def send(name):
            self.cli('submit',name,LOST='1',code=2)
        with ThreadPoolExecutor(2) as ex:
            list(ex.map(send,['甲 1.json','b.json']))
        history=json.loads(self.cli('receipt','--history','--json').stdout)
        self.assertEqual(len({row['batch'] for row in history}),2)
        for i in range(2):
            rows=json.loads(self.cli('receipt','--history','--work-key','mock/test/'+str(i),'--json').stdout)
            self.assertEqual(len(rows),1)

if __name__=='__main__':
    unittest.main()
