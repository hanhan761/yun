import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_route import choose,handoff
class Route(unittest.TestCase):
    def setUp(self):
        self.t=dict(ready=True,work_key='A',release='r',allowed=['th','local'],cpus=2,mem_mib=8192,gpus=0,ready_since=0)
        self.o=dict(self.t,qualified=True,authorized=True,storage_ok=True,at=1,backend='slurm',account_ok=True,nodes=1,nodes_available=2,wall_s=300,budget_s=301,queue_s=10,transfer_s=1,runtime_s=20,target='th')
    def test_holds(self):
        for changes in [dict(qualified=False),dict(release='old'),dict(budget_s=299),dict(nodes_available=0),dict(at=-80),dict(mem_mib=8191),dict(storage_ok=False),dict(runtime_s=float('nan'))]:
            self.assertEqual(choose(self.t,[dict(self.o,**changes)],2),'hold')
        self.assertEqual(choose(dict(self.t,claimed=True),[self.o],2),'reconcile')
    def test_finish(self):
        h=dict(self.o,backend='hq',target='local',runtime_s=24)
        self.assertEqual(choose(self.t,[h,self.o],2),'th')
        self.assertEqual(choose(self.t,[h,dict(self.o,transfer_s=20)],2),'local')
    def test_no_double_claim(self):
        calls=[]
        def send(*args):
            calls.append(args)
            raise TimeoutError
        self.assertEqual(list(handoff([self.t,self.t],lambda _: [self.o],lambda:2,lambda *_:True,send)),[('A','reconcile')])
        self.assertEqual(len(calls),1)
    def test_invalid_telemetry(self):
        for k in ('at','mem_mib','nodes','budget_s','cpus','gpus','wall_s','target'):
            self.assertEqual(choose(self.t,[dict(self.o,**{k:None})],2),'hold')
        self.assertEqual(choose(self.t,[dict(self.o,wall_s=10)],2),'hold')
        self.assertEqual(choose(dict(self.t,allowed='th'),[self.o],2),'hold')
