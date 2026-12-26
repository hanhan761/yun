"""No network. Simulate lost clients, interrupted delivery and duplicate claims."""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import yun_handoff as h
import yun_queue as q


@unittest.skipUnless(os.name=='posix','POSIX coordinator')
class Handoff(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=root=Path(tmp.name)
        (root/'batches').mkdir()
        (root/'pending').mkdir()
        fake=root/'stub.py'
        fake.write_text("import sys,json\ns=json.load(open(sys.argv[2]))\n"
                        "if s['id']==2:sys.exit(1)\nprint(json.dumps(s))\n")
        sha=h.digest(fake.read_bytes())
        h.save(root/'config.json',h.encode(dict(adapters={sha:str(fake)},hq=str(fake),
                                               hq_sha256=sha,server_dir=str(root))))
        self.upload=root/'upload'
        data=h.encode(dict(adapter_sha256=sha,jobs=[dict(id=i) for i in (1,2,3)]))
        self.key=h.digest(data)
        self.upload.write_bytes(data)
        self.status=root/'batches'/self.key/'status.json'

    def accept(self):
        return h.accept(self.root,self.key,self.upload)

    def test_replay_and_failure_isolation(self):
        self.assertEqual(self.accept()['state'],'accepted')
        self.accept()
        self.upload.unlink()
        self.assertEqual(h.drain(self.root),0)
        result=h.load(self.status)
        self.assertEqual(result['state'],'needs_review')
        self.assertEqual([r.get('hq_job_id') for r in result['jobs']],[1,None,3])
        self.assertEqual(result['jobs'][1]['state'],'reconcile_before_retry')
        self.upload.write_bytes((self.status.parent/'payload.json').read_bytes())
        with patch.object(h,'submit') as send:
            self.assertEqual(self.accept(),result)
            h.drain(self.root)
            send.assert_not_called()

    def test_crash_only_pending_rows_resume(self):
        state=self.accept()
        state['jobs'][0]['state']='submitting'
        h.save(self.status,h.encode(state))
        h.drain(self.root)
        rows=h.load(self.status)['jobs']
        self.assertEqual(rows[0]['error'],'interrupted')
        self.assertEqual(rows[2]['hq_job_id'],3)

    def test_tampered_upload(self):
        self.upload.write_bytes(b'{}')
        with self.assertRaises(ValueError):self.accept()
        self.assertFalse(self.status.exists())

    def test_worker_rechecks_digest(self):
        self.accept()
        (self.root/'stub.py').write_text('changed')
        with patch.object(h,'submit') as send:
            self.assertEqual(h.drain(self.root),1)
            send.assert_not_called()
            self.assertTrue((self.root/'pending'/self.key).exists())


class Client(unittest.TestCase):
    def test_bad_identifier(self):
        with self.assertRaises(ValueError):
            q.intake(type('Args',(),dict(action='receipt',batch='../tmp'))())

    def test_one_upload_two_independent_jobs(self):
        from test_yun_queue_admission import spec
        import yunctl
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            pool=root/'pool.json'
            pool.write_text(json.dumps(dict(coordinator='workstation',adapter_sha256='a'*64,server_dir='/srv/hq')))
            files=[]
            for k in ['a','b']:
                item=spec()
                item['tasks'][0]['id']=k
                item['tasks'][0]['work_key']='tests/'+k
                path=root/k
                path.write_text(json.dumps(item))
                files.append(str(path))
            uploaded=[]
            def upload(args):
                uploaded.append(Path(args.local).read_bytes())
                return 0
            with patch.dict(os.environ,{'YUN_QUICK_PARENT':'1'}), patch.object(yunctl,'verify_target',return_value={'platform':'linux'}), \
                 patch.object(yunctl,'require_role'),patch.object(yunctl,'require_protected_confirmation'), \
                 patch.object(yunctl,'cmd_probe',return_value=0),patch.object(yunctl,'cmd_upload',side_effect=upload), \
                 patch.object(yunctl,'cmd_exec',return_value=0) as execute:
                self.assertEqual(q.main(['enqueue',*files,'--pool',str(pool),'--confirm-target','workstation']),0)
                self.assertEqual(len(uploaded),1)
                self.assertEqual(len(json.loads(uploaded[0])['jobs']),2)
                self.assertEqual(execute.call_args.args[0].remote_command[-2],h.digest(uploaded[0]))
                self.assertEqual(q.main(['receipt',h.digest(uploaded[0]),'--pool',str(pool)]),0)
                self.assertFalse(execute.call_args.args[0].write)
                self.assertEqual(len(uploaded),1)
