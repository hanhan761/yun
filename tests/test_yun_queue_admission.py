"""Admission regressions: execution identity, resource guard, concurrency and uncertainty."""
import argparse,copy,importlib.util,json,pathlib,sys,tempfile,unittest
from unittest import mock
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
import yun_queue as q

def spec():
 p=dict(target='workstation',cwd='/release',argv=['/usr/bin/python3','/release/run.py'],output_root='/runs/A',release_manifest='/release/manifest.json',release_sha256='a'*64)
 return dict(schema_version=1,name='one',tasks=[dict(id='A',work_key='project/A/release-a/checkpoint-a',completion=dict(kind='scientific',path='summary.json',field='converged',equals=True),cpus=2,mem_mib=8192,gpus=1,min_vram_mib=4096,placements=[p])])
def policy():return dict(schema_version=1,protected_classes=True,targets={'workstation':{'gpu':dict(cpus=8,mem_mib=16384,vram_mib=24000),'cpu':dict(cpus=4,mem_mib=28000,vram_mib=0)}})
class Admission(unittest.TestCase):
 def test_class_added_without_changing_science(self):
  s=spec();result=q.admitted_spec(s,policy());self.assertEqual(result['tasks'][0]['worker_class'],'gpu');result['tasks'][0].pop('worker_class');self.assertEqual(s,result)
 def test_cpu_always_targets_protected_cpu(self):
  s=spec();s['tasks'][0].update(gpus=0,min_vram_mib=0);self.assertEqual(q.admitted_spec(s,policy())['tasks'][0]['worker_class'],'cpu')
 def test_overcapacity_is_rejected_before_job(self):
  for field,value in [('cpus',9),('mem_mib',16385),('min_vram_mib',24001)]:
   s=spec();s['tasks'][0][field]=value
   with self.assertRaises(ValueError):q.admitted_spec(s,policy())
 def test_managed_pool_requires_shared_work_identity(self):
  s=spec();s['tasks'][0].pop('work_key')
  with self.assertRaisesRegex(ValueError,'work_key'):q.admitted_spec(s,policy())
 def test_unknown_target_is_rejected(self):
  s=spec();s['tasks'][0]['placements'][0]['target']='unapproved'
  with self.assertRaises(ValueError):q.admitted_spec(s,policy())
 def test_rename_and_priority_do_not_duplicate_execution(self):
  t=spec()['tasks'][0];other=copy.deepcopy(t);other.update(id='renamed',priority=900,cpus=4);self.assertEqual(q.work_fingerprint(t),q.work_fingerprint(other))
 def test_new_checkpoint_or_release_is_distinct(self):
  t=spec()['tasks'][0];t.pop('work_key');other=copy.deepcopy(t);other['placements'][0]['release_sha256']='b'*64;self.assertNotEqual(q.work_fingerprint(t),q.work_fingerprint(other))
 def test_work_key_dedups_different_target_subsets(self):
  t=spec()['tasks'][0];t['work_key']='fatigue/P04/v202/recovery-abc';other=copy.deepcopy(t);other['placements'][0]['target']='linux-new';self.assertEqual(q.work_fingerprint(t),q.work_fingerprint(other))
 @unittest.skipIf(sys.platform=='win32','POSIX coordinator file locks')
 def test_uncertain_submission_is_never_retried(self):
  with tempfile.TemporaryDirectory() as temp:
   args=argparse.Namespace(server_dir=pathlib.Path(temp),hq='/fake');s=spec()
   with mock.patch.object(q,'hq_call',side_effect=RuntimeError('transport')) as call:
    with self.assertRaises(RuntimeError):q.submit_contract(args,s)
    with self.assertRaises(ValueError):q.submit_contract(args,s)
    self.assertEqual(call.call_count,1)
   receipts=list((pathlib.Path(temp)/'yun-submissions').glob('*.json'));self.assertEqual(json.loads(receipts[0].read_text())['state'],'submission_uncertain')
 @unittest.skipIf(sys.platform=='win32','POSIX coordinator file locks')
 def test_two_agents_changed_batch_cannot_submit_same_work(self):
  import multiprocessing,time
  with tempfile.TemporaryDirectory() as temp:
   context=multiprocessing.get_context('fork');gate=context.Event();out=context.Queue()
   def run(name):
    s=spec();s['name']=name;s['tasks'][0]['id']=name
    args=argparse.Namespace(server_dir=pathlib.Path(temp),hq='/fake')
    def launch(*unused):
     with open(pathlib.Path(temp)/'launches','a') as stream:stream.write(name+'\n')
     time.sleep(.1);return 0
    q.hq_call=launch;gate.wait()
    try:out.put(q.submit_contract(args,s))
    except ValueError:out.put(2)
   processes=[context.Process(target=run,args=(str(n),)) for n in range(6)]
   for p in processes:p.start()
   gate.set()
   for p in processes:p.join(10);self.assertEqual(p.exitcode,0)
   self.assertEqual(sorted(out.get(timeout=2) for _ in processes),[0,2,2,2,2,2]);self.assertEqual(len((pathlib.Path(temp)/'launches').read_text().splitlines()),1)
if __name__=='__main__':unittest.main()
