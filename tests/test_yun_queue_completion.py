import argparse,hashlib,json,pathlib,sys,tempfile,unittest,subprocess,os
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
import yun_queue as q
class Completion(unittest.TestCase):
 def spec(self):return dict(kind='scientific',path='summary.json',field='converged',equals=True)
 def test_exit_zero_without_convergence_is_incomplete(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);(p/'summary.json').write_text(json.dumps(dict(converged=False)));self.assertEqual(q.completion_outcome(p,self.spec()),('incomplete','completion_contract_unmet'))
 def test_missing_summary_does_not_pass(self):
  with tempfile.TemporaryDirectory() as d:self.assertEqual(q.completion_outcome(d,self.spec())[0],'incomplete')
 def test_formal_boolean_required(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);(p/'summary.json').write_text(json.dumps(dict(converged=1)));self.assertEqual(q.completion_outcome(p,self.spec())[0],'incomplete');(p/'summary.json').write_text(json.dumps(dict(converged=True)));self.assertEqual(q.completion_outcome(p,self.spec()),('verified_by_contract',None))
 def test_symlink_cannot_read_outside_attempt(self):
  if sys.platform=='win32':self.skipTest('Linux output path containment')
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);out=p/'out';out.mkdir();(p/'other.json').write_text(json.dumps(dict(converged=True)));(out/'summary.json').symlink_to(p/'other.json');self.assertEqual(q.completion_outcome(out,self.spec())[0],'incomplete')
 @unittest.skipIf(sys.platform=='win32','Linux real native runner')
 def test_real_runner_fails_unmet_science_after_application_exit_zero(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);script=p/'app.py';script.write_text("import os,json,pathlib\npathlib.Path(os.environ['YUN_QUEUE_OUTPUT_DIR'],'summary.json').write_text(json.dumps(dict(converged=False)))\n");manifest=p/'release.json';raw=json.dumps(dict(schema_version=1,files={'app.py':hashlib.sha256(script.read_bytes()).hexdigest()})).encode();manifest.write_bytes(raw)
   task=dict(id='run',cpus=1,mem_mib=256,gpus=0,completion=self.spec(),placements=[dict(target='test',cwd=str(p),argv=[sys.executable,str(script)],output_root=str(p/'runs'),release_manifest=str(manifest),release_sha256=hashlib.sha256(raw).hexdigest())]);cpu=str(min(os.sched_getaffinity(0)));env=dict(os.environ,HQ_CPUS=cpu,HQ_JOB_ID='test',HQ_TASK_ID='0',HQ_INSTANCE_ID='0');r=subprocess.run([sys.executable,'-c',q.RUNNER,json.dumps(task)],env=env,capture_output=True,text=True);self.assertEqual(r.returncode,65,r.stderr);record=json.loads((p/'runs/run/job-test-task-0-instance-0/execution.json').read_text());self.assertEqual(record['application_exit_code'],0);self.assertEqual(record['scientific_state'],'incomplete');self.assertEqual(record['exit_code'],65)
if __name__=='__main__':unittest.main()
