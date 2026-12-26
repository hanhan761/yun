import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_route import qualify_one, reconcile_one


class Qualification(unittest.TestCase):
    def test_budget(self):
        t = dict(ready=True, purpose='qualification', work_key='q', release='r', allowed=['th'],
                 cpus=1, mem_mib=8192, gpus=0)
        o = dict(t, at=2, qualified=True, authorized=True, storage_ok=True, backend='slurm',
                 target='th', account_ok=True, nodes=1, nodes_available=4, wall_s=30,
                 budget_s=60, queue_s=1, transfer_s=0, runtime_s=15)
        q = dict(production=False, used=30, reserved=0)
        self.assertEqual(qualify_one(t,o,3,q,60),'th')
        self.assertEqual(qualify_one(t,o,3,q,59),'hold')
        self.assertEqual(qualify_one(t,dict(o,nodes=2),3,q,120),'hold')
        self.assertEqual(qualify_one(t,o,3,dict(q,reserved=1),60),'hold')
        self.assertEqual(qualify_one(dict(t,receipt='old'),o,3,q,60),'reconcile')

    def test_replay(self):
        q = dict(production=False, used=2, reserved=40, reserved_job='7', cases={})
        updated = reconcile_one(q,'7','TIMEOUT',43,1)
        self.assertEqual(updated['used'],45)
        self.assertEqual(updated['reserved'],0)
        self.assertIs(reconcile_one(updated,'7','TIMEOUT',43,1),updated)
        for args in [('7','COMPLETED',43,1),('8','FAILED',1,1),('7','RUNNING',43,1),('7','TIMEOUT',43,2)]:
            with self.assertRaises(ValueError):
                reconcile_one(updated,*args)
