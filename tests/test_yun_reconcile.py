import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_reconcile as r


class ReconcileTests(unittest.TestCase):
    def test_contract_and_identity(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d).resolve()
            record=dict(hq_job_id=1,hq_task_id=2,hq_instance_id=0,target='worker',
                        task_id='a',release_sha256='b'*64,state='exited',exit_code=0)
            (folder/'execution.json').write_text(json.dumps(record))
            item=dict(record,directory=str(folder),contract=dict(kind='verification',
                      path='result.json',field='ok',equals=True))
            self.assertEqual(r.outcome(item),'review')
            (folder/'result.json').write_text('{"ok":true}')
            self.assertEqual(r.outcome(item),'verification_passed')
            self.assertEqual(r.outcome(dict(item,hq_instance_id=1)),'review')
            (folder/'result.json').write_text('{"ok":1}')
            self.assertEqual(r.outcome(item),'review')
            item['contract']['path']='../other.json'
            self.assertEqual(r.outcome(item),'review')

    def test_unchanged_samples(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'records.json'
            data={'1/0/0':{'state':'lost_running'}}
            r.save(p,data)
            stat=p.stat()
            for _ in range(1000):r.save(p,data)
            self.assertEqual(stat.st_mtime_ns,p.stat().st_mtime_ns)
            self.assertEqual(list(p.parent.iterdir()),[p])
