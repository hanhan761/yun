import argparse,importlib.util,json,pathlib,sys,tempfile,unittest
from unittest import mock
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
import yunctl as control
import yun_queue as queue
class SharedEntry(unittest.TestCase):
 def test_managed_submit_refuses_before_any_remote_action(self):
  with mock.patch.object(control,'managed_compute_pool',return_value='/private/pool.json'),mock.patch.object(control,'verify_target') as remote:
   with self.assertRaisesRegex(control.YunError,'queue dispatch'):control.cmd_submit(argparse.Namespace(target='workstation'))
   remote.assert_not_called()
 def test_maintenance_exception_still_runs_identity_validation(self):
  with mock.patch.object(control,'managed_compute_pool',return_value='/private/pool.json'),mock.patch.object(control,'verify_target',side_effect=control.YunError('identity gate')):
   with self.assertRaisesRegex(control.YunError,'identity gate'):control.cmd_submit(argparse.Namespace(target='workstation',maintenance_reason='repair pool worker'))
 def test_project_pool_is_discovered_from_child_directory(self):
  with tempfile.TemporaryDirectory() as temp:
   root=pathlib.Path(temp);(root/'.yun-pool.json').write_text(json.dumps(dict(client_config=str(root/'private.json'))));child=root/'child';child.mkdir()
   with mock.patch.object(pathlib.Path,'cwd',return_value=child):self.assertEqual(queue.resolve_pool(None),root/'private.json')
 def test_inline_project_pool_and_incomplete_pool(self):
  with tempfile.TemporaryDirectory() as temp:
   root=pathlib.Path(temp);marker=root/'.yun-pool.json'
   with mock.patch.object(pathlib.Path,'cwd',return_value=root):
    marker.write_text(json.dumps(dict(coordinator='workstation',adapter='a',adapter_sha256='a'*64,hq='h',server_dir='s',spool='p')))
    self.assertEqual(queue.resolve_pool(None),marker)
    marker.write_text('{}')
    with self.assertRaises(ValueError):queue.resolve_pool(None)
 def test_global_pool_for_agents_without_project_marker(self):
  with tempfile.TemporaryDirectory() as temp:
   root=pathlib.Path(temp);cfg=root/'.config/yun/managed-pools.json';cfg.parent.mkdir(parents=True)
   cfg.write_text(json.dumps(dict(schema_version=1,targets={'a':'one.json','b':'one.json','c':'other.json'})))
   with mock.patch.object(pathlib.Path,'cwd',return_value=root),mock.patch.object(pathlib.Path,'home',return_value=root):
    self.assertEqual(queue.resolve_pool(None,{'a','b'}),pathlib.Path('one.json'))
    for targets in ({'a','unknown'},{'a','c'},set()):
     with self.assertRaises(ValueError):queue.resolve_pool(None,targets)
 def test_explicit_pool_overrides_project_selection(self):self.assertEqual(queue.resolve_pool(pathlib.Path('/explicit/pool')),pathlib.Path('/explicit/pool'))
if __name__=='__main__':unittest.main()
