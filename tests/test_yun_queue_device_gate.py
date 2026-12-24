import importlib.util,pathlib,unittest
p=pathlib.Path(__file__).resolve().parents[1]/'scripts/yun_queue.py'
s=importlib.util.spec_from_file_location('queue_preflight',p);q=importlib.util.module_from_spec(s);s.loader.exec_module(q)
class DeviceGate(unittest.TestCase):
 def test_fault_waits_and_recovers_without_application_failure(self):
  state={'state':'running'};seen=[];responses=iter(['driver_library_mismatch','nvml_unavailable',None]);clock=iter([10.,11.,12.,15.]);pauses=[]
  q.wait_for_gpu(state,lambda:seen.append(dict(state)),check=lambda:next(responses),sleep=pauses.append,now=lambda:next(clock))
  self.assertEqual([x['state'] for x in seen],['blocked_device','blocked_device','running'])
  self.assertEqual(pauses,[10,10]);self.assertEqual(state['device_wait_seconds'],5.);self.assertNotIn('device_error',state);self.assertNotIn('exit_code',state)
 def test_healthy_device_does_not_delay(self):
  seen=[];q.wait_for_gpu({},lambda:seen.append(1),check=lambda:None,sleep=lambda _:self.fail('unexpected delay'),now=lambda:1.)
  self.assertEqual(seen,[])
 def test_runner_checks_before_launch_and_cpu_bypasses_gate(self):
  self.assertIn('if task["gpus"]:\n        wait_for_gpu(record, save)',q.RUNNER)
  self.assertLess(q.RUNNER.index('wait_for_gpu(record, save)'),q.RUNNER.index('result = subprocess.run(place["argv"]'))
if __name__=='__main__':unittest.main()
