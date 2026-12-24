import sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_pool_fleet import *
class TestFleet(unittest.TestCase):
 def setUp(self):
  self.sites={'a':dict(free=2,own=0,observed=True),'b':dict(free=1,own=1,observed=True)}
  self.a=dict(site='a',gpus=1,seconds=2)
 def test_intake_distinguishes_pending_and_review(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   (root/'pending').mkdir()
   (root/'pending'/'unpublished.tmp').touch()
   (root/'pending'/('a'*64)).touch()
   folder=root/'batches'/('b'*64)
   folder.mkdir(parents=True)
   (folder/'status.json').write_text('{"state":"needs_review","jobs":[{"index":0,"state":"submitted"},{"index":1,"state":"reconcile_before_retry"}]}')
   status=intake_status(root,time.time())
   self.assertEqual(status['pending_batches'],1)
   self.assertEqual(status['recent_review'],[dict(batch='b'*64,indices=[1])])
 def test_cap(self):
  self.assertEqual(choose([self.a],self.sites,2),self.a)
  self.assertIsNone(choose([dict(self.a,gpus=2)],self.sites,2))
  self.sites['b']['observed']=False
  self.assertIsNone(choose([self.a],self.sites,2))
 def test_uncertain(self):
  with tempfile.TemporaryDirectory() as t:
   def fail(*a):raise TimeoutError()
   item=dict(self.a,script=__file__,sha256=digest(__file__))
   with self.assertRaises(TimeoutError):send_portable('test',[item],self.sites,t,fail)
   self.assertTrue(send_portable('test',[dict(item,site='b')],self.sites,t,fail)['do_not_resubmit'])
 def test_legacy(self):
  self.assertFalse(ready_legs([dict(external_compute=dict(work_key='old'))],Path('.'),0))
 def test_native(self):
  from types import SimpleNamespace
  q=SimpleNamespace(advance=lambda r:'observe',refresh_summary=lambda s:None,yun_native_ids={'Y14'})
  install(q,lambda:[dict(execution_profile='native_vm',hq_job_id=123)],lambda r:False,None,None)
  row=dict(id='Y14',batch_id='x',stage='independent',registered=True)
  self.assertEqual(q.advance(row)['detail']['exclusive_hq'],[123])
  self.assertEqual(q.advance(dict(row,hq_job_id=123)),'observe')
  self.assertEqual(q.advance(dict(row,stage='refine')),'observe')
 def test_resource_native(self):
  from types import SimpleNamespace
  records=[dict(execution_profile='native_vm',hq_job_id=100)]
  q=SimpleNamespace(advance=lambda r:'dispatch',refresh_summary=lambda s:None,yun_native_ids={'Y14'})
  q.native_capacity=lambda row,busy:dict(available=sum(r.get('ram',1) for r in busy)<8,reasons=['memory'])
  install(q,lambda:list(records),lambda r:False,None,None)
  row=dict(id='Y14',batch_id='x',stage='independent',registered=True)
  self.assertEqual(q.advance(row),'dispatch')
  records.append(dict(execution_profile='native_vm',ram=8))
  self.assertEqual(q.advance(row)['detail']['reasons'],['memory'])
  self.assertEqual(q.advance(dict(row,hq_job_id=200)),'dispatch')

class Pressure(unittest.TestCase):
 def setUp(self):
  self.workers=[dict(id=3,hostname='ps',running=0,gpu=True),dict(id=4,hostname='ps',running=0,gpu=False)]
  self.wait=dict(job=10,task=0,state='waiting',ready=True,dependencies=[],eligible_workers=[7],gpus=1,
                 requests=[dict(resources=[dict(resource='yun/host/gpu/'+hashlib.sha256(b'linux-new').hexdigest()[:16])])])
 def sample(self,*tasks,now=50):
  return queue_pressure(dict(workers=self.workers,tasks=tasks,observed_at=40,ready_waiting=1),'ps','workstation',now,100)
 def test_other_host(self):
  p=self.sample(self.wait)
  self.assertEqual(p['gpu']['reason'],'other_placements_only')
  self.assertEqual(p['cpu']['reason'],'no_waiting_tasks')
 def test_dependencies(self):
  self.assertEqual(self.sample(dict(self.wait,dependencies=[0],ready=False))['gpu']['reason'],'dependencies_pending')
  self.assertEqual(self.sample(dict(self.wait,dependencies=None,ready=False))['gpu']['reason'],'unknown_contract_or_dependency')
 def test_busy_and_idle(self):
  task=dict(self.wait,eligible_workers=[3])
  self.assertEqual(self.sample(task)['gpu']['reason'],'matching_backlog')
  self.workers[0]['running']=1
  busy=self.sample(task,dict(task,state='running',worker=3))['gpu']
  self.assertEqual(busy['running'],1)
  self.assertEqual(busy['reason'],'matching_workers_busy')
 def test_capacity_and_stale(self):
  self.wait['requests'][0]['resources'][0]['resource']='yun/host/gpu/'+hashlib.sha256(b'workstation').hexdigest()[:16]
  self.assertEqual(self.sample(self.wait)['gpu']['reason'],'no_matching_worker_capacity')
  self.assertEqual(self.sample(self.wait,now=151)['state'],'stale_or_incomplete')

if __name__=='__main__':unittest.main()
