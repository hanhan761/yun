import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_usage as u
from yun_pool_elastic import plan,ready_order
from test_yun_pool_packing import row

class Usage(unittest.TestCase):
    def test_partial_and_gaps(self):
        data=[(104,8,60,None,2,1,0,0),(396,6,20,80,4,0,1,1)]
        r=u.windows(data,400)['5m']
        self.assertEqual((r['seconds'],r['cpu'],r['gpu'],r['gpu_reserved_s']),(10,36,80,4))
        self.assertEqual(r['gpu_idle_ready_s'],6)
        self.assertEqual(u.windows([],400),{})
    def test_bidirectional(self):
        tasks=[row(i,1,1024)[0] for i in (1,2)]
        snap=dict(tasks=tasks,workers=[],observed_at=10)
        def pick(host):
            return plan(dict(target=host,shared_pool=True,max_age=20,overhead_mib=512,_spread=True),snap,{1},1536,11)['slots'][0]['job']
        self.assertNotEqual(pick('linux-new'),pick('workstation'))
        tasks[0]['priority']=10000
        self.assertEqual(pick('linux-new'),pick('workstation'))
        self.assertFalse(ready_order(snap,snap,80))

    def test_outcomes(self):
        import yun_pool_fleet as fleet
        from unittest.mock import patch
        import json
        rows=[dict(state=state,finished_at='2026-01-01T00:00:00.000000000Z')
              for state in ('finished','failed','aborted')]
        with patch('subprocess.check_output',side_effect=[json.dumps([dict(id=2,task_count=4)]),
                json.dumps({'2':rows+[dict(state='running')]})]):
            res=fleet.hq_counts(dict(hq='hq',client_dir='x'),1767226000)
        self.assertEqual(res['windows']['5m']['finished'],0)
        self.assertEqual(res['windows']['30m'],dict(finished=1,failed=1,cancelled=0))
