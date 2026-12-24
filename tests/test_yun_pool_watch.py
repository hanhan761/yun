import importlib.util,pathlib,sys,unittest,time,types
from unittest import mock
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
import yun_pool_watch as w
class Watch(unittest.TestCase):
 def worker(self):return dict(id=1,ended=None,configuration=dict(hostname='host',resources=dict(resources=[dict(name='cpus',kind='list',values=['1','2']),dict(name='legacy',kind='sum',size=10000),dict(name='gpus/nvidia',kind='list',values=['0'])])))
 def cfg(self):return dict(deadline=time.time()+100,hostname='host',migrations=[dict(unit='yun-test.service',kind='gpu',cpus=[1,2],legacy_tag='legacy',protected_tag='protected',installed_sha256={})])
 def test_persistent_pool_has_no_scientific_expiry(self):
  cfg=self.cfg();cfg['deadline']=None
  with mock.patch.object(w.subprocess,'run',return_value=types.SimpleNamespace(stdout='inactive')):self.assertEqual(w.migrate(cfg,dict(tasks=[])),[])
 def test_fixed_point_resource_scale(self):self.assertTrue(w.fits(dict(resources=[dict(resource='cpus',request=dict(Compact=20000))]),w.resources(self.worker())))
 def test_unknown_request_is_not_misreported_eligible(self):self.assertFalse(w.fits(dict(resources=[dict(resource='cpus',request=dict(All=1))]),w.resources(self.worker())))
 def exercise(self,assigned=0,waiting=False,cuda='',protected=False,inactive=False):
  worker=self.worker()
  if protected:worker['configuration']['resources']['resources'].append(dict(name='protected',kind='sum',size=10000))
  def hq(cfg,args):return [worker] if args==['worker','list'] else [dict(runtime_info=dict(SingleNodeTasks=dict(assigned_tasks=assigned,running_tasks=assigned)))]
  with mock.patch.object(w,'hq',side_effect=hq),mock.patch.object(w.subprocess,'run',return_value=types.SimpleNamespace(stdout='inactive' if inactive else 'active')),mock.patch.object(w,'run',return_value=cuda) as calls:
   result=w.migrate(self.cfg(),dict(tasks=[dict(state='waiting',eligible_workers=[1])] if waiting else []));return result,calls.call_args_list
 def test_busy_worker_is_never_restarted(self):r,c=self.exercise(assigned=1);self.assertEqual(r[0]['state'],'waiting_active_tasks');self.assertEqual(c,[])
 def test_legacy_pending_work_blocks_migration(self):r,c=self.exercise(waiting=True);self.assertEqual(r[0]['state'],'waiting_legacy_backlog');self.assertEqual(c,[])
 def test_live_cuda_blocks_idle_gpu_restart(self):r,c=self.exercise(cuda='123');self.assertEqual(r[0]['state'],'waiting_cuda');self.assertFalse(any('restart' in a.args[0] for a in c))
 def test_idle_migrates_once(self):r,c=self.exercise();self.assertEqual(r[0]['state'],'idle_migration_started');self.assertTrue(any('restart' in a.args[0] for a in c))
 def test_protected_or_manually_stopped_worker_is_untouched(self):
  for kw in [dict(protected=True),dict(inactive=True)]:r,c=self.exercise(**kw);self.assertEqual(c,[])
if __name__=='__main__':unittest.main()
