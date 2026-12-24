import unittest,sys,random
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_pool_elastic import improve_pack,plan,tag

def row(job,cores,mib,priority=10,targets=2):
    req=[dict(resources=[dict(resource=k,request=dict(Compact=v*10000))
                         for k,v in [(tag(host),1),('cpus',cores),('mem',mib)]])
         for host in ['workstation','linux-new'][:targets]]
    return (dict(job=job,task=0,priority=priority,requests=req,ready=True,state='waiting',
                 gpus=0,eligible_workers=[]),cores,mib)

class Packing(unittest.TestCase):
    def test_replay(self):
        rows=[row(3948,4,8192),row(3952,2,12288),row(3947,2,2048,0,1)]
        cfg=dict(shared_pool=True,target='workstation',overhead_mib=512,max_age=15)
        snap=dict(observed_at=1,tasks=[r[0] for r in rows],workers=[])
        def simulate():
            return plan(cfg,snap,set(range(5)),16371,2)
        result=simulate()
        self.assertEqual(result['packing_gain'],1)
        self.assertEqual([s['job'] for s in result['slots']],[3952,3947])
        self.assertEqual([s['cpus'] for s in result['slots']],[[0,1],[2,3]])
        self.assertEqual(result['blocked'][0]['job'],3948)
        for field,value in [('ready',False),('gpus',1),('job',4000)]:
            t=rows[-1][0];old=t[field];t[field]=value
            self.assertEqual(simulate()['packing_gain'],0)
            t[field]=old
    def test_keep_priority_and_threads(self):
        for rows,cores,mem in [
            ([row(3878,4,14336),row(3928,4,8192),row(3927,1,6144,1),row(3927,1,6144,1)],16,24627),
            ([row(4044,4,32768),row(4070,2,3072),row(3930,1,24576,1)],35,35538),
            ([row(20,4,8192),row(1,2,6144,1),row(2,2,6144,1)],4,14000)]:
            self.assertFalse(improve_pack(rows,cores,mem,512)[1])
    def test_random_limits(self):
        rng=random.Random(1224)
        for _ in range(500):
            cores=rng.randint(1,32);mem=rng.randint(1000,96000)
            rows=[row(i,rng.randint(1,8),rng.randint(1,32)*1024) for i in range(24)]
            rng.shuffle(rows)
            selected,gain=improve_pack(rows,cores,mem,512)
            c=m=n=0
            for _,x,y in rows:
                if c+x<=cores and m+y+512<=mem:c+=x;m+=y+512;n+=1
            self.assertEqual(len(selected),n+gain)
            self.assertTrue(c<=sum(rows[i][1] for i in selected)<=cores)
            self.assertLessEqual(sum(rows[i][2]+512 for i in selected),mem)
