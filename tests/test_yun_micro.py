import json, random, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from test_yun_pool_packing import row
import yun_pool_elastic as e


class Micro(unittest.TestCase):
    def test_fallback(self):
        self.assertEqual([e.calibrated(i) for i in (0,16,41,250,True)],[512,96,112,512,512])
        with tempfile.TemporaryDirectory() as d, patch.object(e,'signature',return_value='current'):
            root=Path(d)
            cfg=dict(overhead_mib=512)
            for samples,sig in [(19,'current'),(20,'old')]:
                (root/'micro.json').write_text(json.dumps(dict(signature=sig,samples=samples,extra_mib=16)))
                self.assertEqual(e.micro_budget(root,cfg,[]),512)
            (root/'micro.json').write_text(json.dumps(dict(signature='current',samples=20,extra_mib=16)))
            self.assertEqual(e.micro_budget(root,cfg,[dict(micro_fault=True)]),512)
            self.assertTrue((root/'micro.disabled').exists())

    def test_fit(self):
        t=row(4255,1,1024,10000)[0]
        snap=dict(observed_at=1,tasks=[t],workers=[])
        cfg=dict(target='linux-new',shared_pool=True,max_age=10,overhead_mib=512)
        def test(mem):
            return e.plan(cfg,snap,{1},mem,2)
        self.assertEqual(test(1132)['blocked'][0]['missing_mib'],404)
        cfg['_micro']=96
        self.assertEqual(test(1132)['slots'][0]['overhead_mib'],96)
        self.assertEqual(test(1119)['slots'],[])
        self.assertEqual(test(1536)['slots'][0]['overhead_mib'],512)
        self.assertEqual(e.plan(cfg,snap,{1},1132,30)['state'],'stale')

    def test_random(self):
        rng=random.Random(4255)
        for _ in range(100000):
            rows=[row(i,rng.choice([1,1,2,4]),rng.choice([128,1024,2048,8192]),
                      rng.choice([10000,10,0])) for i in range(12)]
            rows.sort(key=lambda r:-r[0]['priority'])
            cores,mem=rng.randint(1,16),rng.randint(512,24000)
            old,_=e.improve_pack(rows,cores,mem,512)
            chosen,costs,_=e.pack_costs(rows,cores,mem,512,96)
            self.assertTrue(old<=chosen)
            self.assertLessEqual(sum(rows[i][1] for i in chosen),cores)
            self.assertLessEqual(sum(rows[i][2]+costs[i] for i in chosen),mem)
            self.assertTrue(all(costs[i]==512 or (rows[i][1]==1 and rows[i][2]<=1024) for i in chosen))
