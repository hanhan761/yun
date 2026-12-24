import importlib.util,pathlib,sys,unittest,types
from unittest import mock
# fcntl is used only by the Linux runtime; these tests inspect argv, never lease GPUs.
if sys.platform=='win32':sys.modules.setdefault('fcntl',types.ModuleType('fcntl'))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
import yun_pool_worker as w
class Worker(unittest.TestCase):
 def cfg(self):return dict(gpu=True,hq='/hq',worker_server_dir='/private',worker_args=['--detect-resources=none','--resource=yun/host/gpu/abc=sum(1000000)','--resource=gpus/nvidia=[0]'],work_dir='/work')
 def test_gpu_rejects_legacy_and_cpu_tags(self):
  for tag in ['--resource=yun/host/abc=sum(1)','--resource=yun/host/cpu/abc=sum(1)']:
   c=self.cfg();c['worker_args'].append(tag)
   with self.assertRaises(ValueError):w.command(c)
 def test_worker_has_no_experiment_time_limit(self):self.assertFalse(any('time-limit' in x for x in w.command(self.cfg())))
if __name__=='__main__':unittest.main()
