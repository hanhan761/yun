import json,sys,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_ready as r
from test_yun_queue_admission import spec

class Ready(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.paths=[Path(work.name)/str(i) for i in range(4)]
        for i,p in enumerate(self.paths):
            job=spec();job['tasks'][0]['id']='case'+str(i)
            job['tasks'][0]['work_key']='demo/'+str(i)
            p.write_text(json.dumps(job))
    def test_conflict_blocks_both_not_other_dags(self):
        self.paths[1].write_bytes(self.paths[0].read_bytes())
        self.paths[2].write_text('bad')
        good,bad=r.partition(self.paths)
        self.assertEqual(list(good),[3])
        self.assertEqual(set(bad),{0,1,2})
        self.assertFalse(r.partition(self.paths,['linux-new'])[0])
    def test_no_partial_dag(self):
        job=spec()
        job['tasks'][0]['deps']=['missing']
        self.paths[0].write_text(json.dumps(job))
        received=[]
        def admit(args):
            received.extend(p.read_bytes() for p in args.manifests)
            return 0
        with patch.object(r.queue,'intake',side_effect=admit) as send,patch.object(Path,'cwd',return_value=self.paths[0].parent):
            self.assertEqual(r.main([*map(str,self.paths),'--confirm-target','workstation']),3)
            self.assertEqual(received,[p.read_bytes() for p in self.paths[1:]])
            self.assertEqual(send.call_count,1)
            self.assertEqual(r.main([str(self.paths[0]),'--confirm-target','workstation']),2)
            self.assertEqual(send.call_count,1)
