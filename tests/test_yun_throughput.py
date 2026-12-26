import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_pool_watch as watch
from yun_cpu_meter import report
from yun_pool_elastic import WideCost, overhead_for, pack_costs, throughput_pack


class Throughput(unittest.TestCase):
    def test_fixed_denominator(self):
        rows=[(t,6,33) for t in range(6,1801,6)]
        self.assertTrue(report(rows,1800,38,85)['passed'])
        self.assertFalse(report(rows[20:],1800,38,85)['passed'])
        self.assertFalse(report([(t,6,5) for t,_,_ in rows],1800,8,65)['passed'])

    def test_calibrated_only(self):
        rows=[({},4,2048)]
        self.assertFalse(pack_costs(rows,4,2156,512,96)[0])
        self.assertTrue(pack_costs(rows,4,2156,512,WideCost(96))[0])
        self.assertEqual(overhead_for(4,2049,512,WideCost(96)),512)

    def test_partial_batch_rejected(self):
        jobs=[dict(id=i,task_stats=dict(waiting=1,running=0)) for i in [1,3]]
        with patch.object(watch,'hq',side_effect=[[],jobs,[{'info':{'id':1}}],{}]) as h:
            with self.assertRaises(RuntimeError):watch.collect({'active_only':True})
            self.assertEqual(h.call_args_list[2].args[1][-1],'1,3')

    def test_core_first(self):
        rows=[({'priority':10,'requests':[1,2]},n,m) for n,m in [(1,1024),(1,1024),(4,2048)]]
        self.assertEqual(throughput_pack(rows,4,3072,512,512,True)[0],{2})

    def test_partial_probe(self):
        from yun_pool_elastic import tag, plan
        key=tag('linux-new')
        cfg=dict(target='linux-new',shared_pool=True,overhead_mib=512,max_age=20)
        def task(j,c,m,state):
            r=[dict(resource=k,request={'Compact':n*10000}) for k,n in [(key,1),('mem',m),('cpus',c)]]
            return dict(requests=[{'resources':r}],worker=1,eligible_workers=[1],state=state,job=j,task=0,gpus=0,ready_since=1)
        w=dict(id=1,capacity={key:10,'mem':32768,'cpus':4},running=1)
        snap=dict(observed_at=201,workers=[w],tasks=[task(1,1,24576,'running'),task(2,2,3072,'waiting')])
        self.assertFalse(plan(cfg,snap,{8,9},4096,202)['slots'])
        cfg['_allow_partial']=True
        self.assertTrue(plan(cfg,snap,{8,9},4096,202)['slots'][0]['partial_probe'])
        self.assertFalse(plan(cfg,snap,{8,9},3000,202)['slots'])
