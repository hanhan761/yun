"""Queue-level regressions: no SSH, no actual services or GPU jobs."""
import json, sys, tempfile, time, unittest, types, socket, hashlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_pool_elastic as e
import yun_pool_watch as watch
import yun_pool_fleet as fleet


def variant(target):
    resources={e.tag(target):1,'mem':1024,'cpus':2}
    return dict(resources=[dict(resource=k,request=dict(Compact=v*10000))
                           for k,v in resources.items()])


class Parallel(unittest.TestCase):
    def setUp(self):
        self.cfg=dict(target='linux-new',prefix='jaxfem-',max_age=90,overhead_mib=512,
                      hostname=socket.gethostname(),cores=list(range(8)))
        self.tasks=[dict(job=1,task=i,state='waiting',name='jaxfem-example',
                         requests=[variant('workstation'),variant('linux-new')],
                         gpus=0,ready=True,eligible_workers=[]) for i in range(5)]
        self.snap=dict(tasks=self.tasks,workers=[],observed_at=time.time(),
                       waiting=5,running=0,gpu_waiting=0)

    def slots(self):
        return e.plan(self.cfg,self.snap,set(range(8)),6144,time.time())['slots']

    def test_variants_priority_and_dependency(self):
        self.tasks[0]['ready']=False
        self.tasks[4]['priority']=10
        self.tasks[2]['requests']=[variant('workstation')]
        self.assertEqual([s['task'] for s in self.slots()],[4,1,3])

    def test_shared_pool_ignores_project_name_not_host_or_device(self):
        for i,t in enumerate(self.tasks):
            t['name']='other-project-'+str(i)
        self.assertEqual(self.slots(),[])
        self.cfg['shared_pool']=True
        self.tasks[0]['gpus']=1
        self.tasks[1]['requests']=[variant('workstation')]
        self.tasks[2]['ready']=False
        self.assertEqual([s['task'] for s in self.slots()],[3,4])

    def test_partial_worker(self):
        self.snap['workers']=[dict(id=1,running=1,capacity={
            'cpus':6,'mem':8192,e.tag('linux-new'):100})]
        for t in self.tasks:t['eligible_workers']=[1]
        self.tasks[0].update(state='running',worker=1)
        self.assertEqual([s['task'] for s in self.slots()],[3,4])

    def test_dependency_rows(self):
        table='| Task ID | 0 |\n| Dependencies | |\n| Task ID | 1 |\n| Dependencies | 0, 2 |'
        with patch.object(watch,'run',return_value=table):
            self.assertEqual(watch.dependencies(dict(hq='hq',client_dir='hq'),1,
                [dict(id=i,state='waiting') for i in range(3)]),{0:[],1:[0,2]})

    def test_tick(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'pool.json'
            snap=Path(tmp)/'snap.json'
            snap.write_text(json.dumps(self.snap))
            path.write_text(json.dumps(dict(self.cfg,hq=str(snap),snapshot=str(snap),
                sha256=hashlib.sha256(snap.read_bytes()).hexdigest(),worker_server_dir=tmp)))
            lock=types.SimpleNamespace(LOCK_EX=1,LOCK_NB=2,flock=lambda *args:None)
            with patch.dict(sys.modules,{'fcntl':lock}), patch.object(watch,'collect',return_value=self.snap), \
                 patch.object(e,'inventory',return_value=(set(range(8)),6144,[],10000)), \
                 patch.object(e.subprocess,'run') as launch:
                self.assertEqual(e.tick(path,False)['launched'],[])
                launch.assert_not_called()
                result=e.tick(path,True)
                self.assertEqual(launch.call_count,4)
                self.assertEqual([x['cpus'] for x in result['launched']],[[0,1],[2,3],[4,5],[6,7]])
                launch.side_effect=[OSError(),None,None,None]
                result=e.tick(path,True)
                self.assertEqual(len(result['launched']),3)
                self.assertEqual(result['launch_errors'][0]['cpus'],[0,1])

    def test_live_queue_ignores_empty_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'pool.json'
            snap=Path(tmp)/'snap.json'
            snap.write_text(json.dumps(dict(self.snap,tasks=[],waiting=0)))
            path.write_text(json.dumps(dict(self.cfg,hq=str(snap),snapshot=str(snap),
                sha256=hashlib.sha256(snap.read_bytes()).hexdigest(),worker_server_dir=tmp)))
            lock=types.SimpleNamespace(LOCK_EX=1,LOCK_NB=2,flock=lambda *args:None)
            with patch.dict(sys.modules,{'fcntl':lock}), patch.object(watch,'collect',return_value=self.snap) as collect, patch.object(e,'inventory',return_value=(set(range(8)),1536,[],10000)), patch.object(e.subprocess,'run') as launch:
                result=e.tick(path,True,shared_pool=True)
                self.assertEqual(launch.call_count,1)
                self.assertEqual(result['blocked'][0]['missing_mib'],1536)
                self.assertTrue(collect.call_args.args[0]['active_only'])
                self.assertEqual(json.loads((path.parent/'live-queue.json').read_bytes())['waiting'],5)
                collect.side_effect=RuntimeError('HQ offline')
                with self.assertRaises(RuntimeError):e.tick(path,True,shared_pool=True)
                self.assertEqual(launch.call_count,1)

    def test_slurm_cpu_only(self):
        def output(s):return dict(exit_code=0,stdout=s)
        sample=dict(gpus=[0,1],slurm_nodes=output('GresUsed=gpu:v100:1'),
                    own_queue=output('1|RUNNING|N/A|1|2|n\n2|PENDING|gres:gpu:1|1|2|n'))
        self.assertEqual(fleet.slurm_capacity(sample),dict(own=1,free=1))

class Wave(unittest.TestCase):
    def test_wave(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import threading
        import yun_queue as queue
        from test_yun_queue import contract
        with tempfile.TemporaryDirectory() as tmp:
            paths=[Path(tmp)/name for name in ('left.json','right.json')]
            barrier=threading.Barrier(2)
            def send(command, **kw):
                spec=json.loads(Path(command[command.index('dispatch')+1]).read_bytes())
                barrier.wait(timeout=5)
                return types.SimpleNamespace(returncode=int(spec['name']=='right'),stdout=json.dumps(dict(id=42,name=spec['name'])),stderr='')
            for path in paths:
                spec=contract()
                spec['name']=path.stem
                for task in spec['tasks']:
                    for p in task['placements']:p['output_root']+='/'+path.stem
                    task['work_key']=path.stem+'/'+task['id']+'/v1'
                path.write_text(json.dumps(spec))
            argv=['dispatch',*map(str,paths),'--pool','same.json','--confirm-target','workstation']
            stream=StringIO()
            with patch.object(queue.subprocess,'run',side_effect=send) as calls, redirect_stdout(stream):
                self.assertEqual(queue.main(argv),2)
                self.assertEqual(calls.call_count,2)
                rows=[json.loads(line) for line in stream.getvalue().splitlines()]
                self.assertEqual({json.loads(r['receipt'])['name']:r['state'] for r in rows},
                                 {'left':'submitted','right':'reconcile_before_retry'})
                self.assertEqual([r.get('hq_job_id') for r in rows if r['state']=='submitted'],[42])
                paths[1].write_bytes(paths[0].read_bytes())
                with self.assertRaises(ValueError):queue.dispatch_wave(types.SimpleNamespace(
                    manifest=paths[0],additional=paths[1:]))
                self.assertEqual(calls.call_count,2)
                paths[1].write_text(json.dumps(dict(spec,name='right')))
                calls.side_effect=None
                calls.return_value=types.SimpleNamespace(returncode=0,stdout='{"id":true}',stderr='')
                self.assertEqual(queue.main(argv),2)
                for line in stream.getvalue().splitlines()[-2:]:
                    self.assertEqual(json.loads(line)['state'],'reconcile_before_retry')
