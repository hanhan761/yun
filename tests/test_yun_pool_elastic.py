import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_pool_elastic import plan,tag
class TestElastic(unittest.TestCase):
 def setUp(self):
  self.cfg=dict(prefix='jaxfem-',target='linux-new',max_age=90,overhead_mib=512)
  self.t=dict(job=2,task=0,name='jaxfem-x',state='waiting',gpus=0,eligible_workers=[],requests=[dict(resources=[dict(resource=k,request=dict(Compact=v*10000)) for k,v in [(tag('linux-new'),1),('mem',16384),('cpus',4)]])])
 def slots(self,ram=40000,now=100,workers=()):
  return plan(self.cfg,dict(observed_at=90,workers=workers,tasks=[self.t,dict(self.t,job=3)]),set(range(8)),ram,now).get('slots',[])
 def test_backfill(self):
  a,b=self.slots();self.assertFalse(set(a['cpus'])&set(b['cpus']))
  self.assertEqual(len(self.slots(17000)),1)
  self.assertFalse(self.slots(16000))
  self.assertFalse(self.slots(now=190))
 def test_busy(self):
  self.t['eligible_workers']=[5]
  self.assertEqual(len(self.slots(workers=[dict(id=5,running=0)])),1)
  self.assertEqual(len(self.slots(workers=[dict(id=5,running=1)])),2)
 def test_boundaries(self):
  for key,val in [('gpus',1),('state','running'),('name','other')]:
   old=self.t[key];self.t[key]=val;self.assertFalse(self.slots());self.t[key]=old
  self.cfg['target']='workstation';self.assertFalse(self.slots())

 def test_sibling_exclusion(self):
  from yun_pool_elastic import distinct_cores
  self.assertEqual(distinct_cores({0,1,2,3,16,17,18,19},[{'cores':[17]}],lambda c:c%16),{0,2,3})
 def test_reclaim_fragmented(self):
  self.t['requests'][0]['resources'][1]['request']['Compact']=24576*10000
  self.assertFalse(self.slots(2048))
  self.assertEqual(len(self.slots(38912)),1)
 def test_legacy_scope(self):
  self.t['requests'][0]['resources'][0]['resource']=tag('linux-new').replace('/cpu/','/')
  self.assertFalse(self.slots())
  self.cfg.update(legacy_cpu=True,shared_pool=True)
  self.assertEqual(len(self.slots()),2)
  self.t['gpus']=1
  self.assertFalse(self.slots())


 def test_padding_is_bounded_and_never_displaces(self):
  from yun_pool_elastic import pad_spare
  slots=self.slots()
  pad_spare(slots,{'4:16384':16000},33792,512)
  self.assertEqual(sum(s['padding_mib'] for s in slots),0)
  pad_spare(slots,{'4:16384':16384},35000,512)
  self.assertEqual(sum(s['padding_mib'] for s in slots),1208)
  self.assertEqual([s['ram'] for s in slots],[16384,16384])
  pad_spare(slots,{'4:16384':99999},50000,512)
  self.assertEqual([s['padding_mib'] for s in slots],[2048,2048])

if __name__=='__main__':unittest.main()
