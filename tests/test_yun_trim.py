import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_pool_elastic as e

class FinishOnly(unittest.TestCase):
    def test_enforced_identity(self):
        with tempfile.TemporaryDirectory() as d,patch.object(e,'__file__',str(Path(d)/'planner.py')):
            group=Path(d)/'yun-elastic-worker-123.service'
            p=Path(d)/'1234';p.mkdir()
            (p/'stat').write_text('1234 (hq) '+'0 '*19+'987')
            folder=Path(d)/'worker-123';folder.mkdir()
            record=folder/'finish-only.json'
            def debit(limit=25088):return e.retired_charge(group,p,32768,512,limit)
            self.assertEqual(debit(),33280)
            proof=dict(unit=group.name,pid=1234,ticks='987',advertised=32768,limit=25088,contract=24576,finish_only=True)
            record.write_text(json.dumps(proof))
            self.assertEqual(debit(),25088)
            self.assertEqual(debit(33280),33280)
            self.assertEqual(debit(34708),34708)
            for field,value in [('ticks','999'),('contract',24600),('finish_only',False),('pid',1235),('unit','other')]:
                record.write_text(json.dumps(dict(proof,**{field:value})))
                self.assertEqual(debit(),33280)
