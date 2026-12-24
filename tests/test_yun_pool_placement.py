import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_pool_watch import task_definitions

class SparseTasks(unittest.TestCase):
 def test_sparse(self):
  rows=[dict(id=i) for i in (2,5,8)]
  graph=[dict(resources=[32],priority=1) for i in rows]
  self.assertEqual(set(task_definitions([dict(graph=graph)],rows)),{2,5,8})
  graph[1]['priority']=2
  self.assertEqual(task_definitions([dict(graph=graph)],rows),{})
  for row,item in zip(rows,graph):item.update(row)
  self.assertEqual(task_definitions([dict(graph=graph)],rows)[5]['priority'],2)

from unittest.mock import patch
from yun_pool_elastic import idle_reserve, quiet_host

class Reserve(unittest.TestCase):
 @patch('yun_pool_elastic.quiet_host',return_value=True)
 def test_only_admit_idle_single_worker(self,quiet):
  c=dict(target='workstation',hostname='ps',reserve_mib=20480,idle_reserve_mib=18432,
         cpu_pool_mib=38912,overhead_mib=512)
  s=dict(gpu_waiting=0,tasks=[dict(requests=[1],gpus=0)])
  a=[dict(gpu=True,ram=16384)]
  r=dict(blocked=[dict(mem_mib=32768,missing_threads=0)])
  self.assertTrue(idle_reserve(c,s,a,r,51712))
  for x in (dict(target='linux-new'),dict(idle_reserve_mib=None),dict(overhead_mib=256)):
   self.assertFalse(idle_reserve(dict(c,**x),s,a,r,52000))
  for x in (dict(gpu_waiting=1),dict(tasks=[dict(requests=[])]),dict(tasks=[dict(requests=[1],gpus=1)])):
   self.assertFalse(idle_reserve(c,dict(s,**x),a,r,52000))
  self.assertFalse(idle_reserve(c,s,a,r,51711))
  self.assertFalse(idle_reserve(c,s,a+a,r,52000))
  from yun_pool_elastic import tag
  gpu=dict(gpus=1,state='waiting',requests=[dict(resources=[dict(resource=tag('linux-new').replace('/cpu/','/gpu/'))])])
  self.assertTrue(idle_reserve(c,dict(s,gpu_waiting=1,tasks=[gpu]),a,r,52000))
  gpu['requests'].append(dict(resources=[]))
  self.assertFalse(idle_reserve(c,dict(s,gpu_waiting=1,tasks=[gpu]),a,r,52000))
  quiet.return_value=False
  self.assertFalse(idle_reserve(c,s,a,r,52000))

 @patch('yun_pool_elastic.subprocess.check_output')
 @patch('yun_pool_elastic.Path.read_text')
 def test_pressure(self,read,query):
  read.return_value='some avg10=0 avg60=0.01\nfull avg10=0 avg60=0'
  self.assertFalse(quiet_host())
  query.assert_not_called()
  read.return_value=read.return_value.replace('0.01','0')
  query.side_effect=['','0','1234','', '80',OSError()]
  self.assertTrue(quiet_host())
  for _ in range(3):self.assertFalse(quiet_host())

class LargeWorker(unittest.TestCase):
 def test_outstanding_commitment(self):
  from tempfile import TemporaryDirectory
  from yun_pool_elastic import committed_growth
  with TemporaryDirectory() as tmp:
   group=Path(tmp)
   self.assertEqual(committed_growth(33280,group),33280)
   (group/'memory.stat').write_text('anon 1073741824\nfile 4294967296\n')
   self.assertEqual(committed_growth(33280,group),32256)
   (group/'memory.stat').write_text('anon bad')
   self.assertEqual(committed_growth(33280,group),33280)
