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

class Throughput(unittest.TestCase):
    def test_real_release_window_and_next_turn(self):
        rows=[row(4161,2,43*1024,10,1),row(4250,4,12288),row(4250,4,16384),row(4250,4,12288)]
        for i,r in enumerate(rows):r[0]['task']=i
        cfg=dict(shared_pool=True,target='workstation',overhead_mib=512,max_age=15)
        snap=dict(observed_at=1,tasks=[r[0] for r in rows],workers=[])
        def run():return plan(cfg,snap,set(range(12)),45056,2)
        self.assertEqual(len(run()['slots']),1)
        cfg['_throughput']=True
        self.assertEqual(len(run()['slots']),3)
        self.assertEqual(run()['deferred'],[[4161,0]])
        rows[0][0]['yielded']=True
        self.assertEqual([s['job'] for s in run()['slots']],[4161])
        rows[0][0].pop('yielded')
        rows[0][0]['priority']=10000
        self.assertEqual([s['job'] for s in run()['slots']],[4161])
        rows[0][0]['priority']=10
        for r in rows[1:]:r[0]['priority']=0
        self.assertEqual([s['job'] for s in run()['slots']],[4161])

    def test_bounds(self):
        from yun_pool_elastic import throughput_pack,pack_costs
        rng=random.Random(207)
        for _ in range(2500):
            rows=[row(i,rng.randint(1,5),rng.choice([1024,4096,12288,24576]),rng.choice([10000,10,0])) for i in range(18)]
            rows.sort(key=lambda r:-r[0]['priority'])
            args=(rows,rng.randint(1,32),rng.randint(100,90000),512,rng.choice([96,512]))
            base,_,_=pack_costs(*args)
            chosen,costs,_,skipped=throughput_pack(*args)
            self.assertEqual(base-chosen,skipped)
            self.assertTrue(all(rows[i][0]['priority']<10000 for i in skipped))
            self.assertGreaterEqual(len(chosen),len(base))
            self.assertLessEqual(sum(rows[i][2]+costs[i] for i in chosen),args[2])
            self.assertTrue(sum(rows[i][1] for i in base)<=sum(rows[i][1] for i in chosen)<=args[1])
            for p in (10,10000):
                count=lambda ids:sum(rows[i][0]['priority']>=p for i in ids)
                self.assertGreaterEqual(count(chosen),count(base))
