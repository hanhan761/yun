import pathlib,sqlite3,sys,tempfile,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
from yun_website_notify import Outbox
class Client:
    def __init__(self): self.calls=[]; self.fail=True
    def request(self,route,payload,key,retries):
        self.calls.append((payload['event_id'],key))
        if self.fail: raise OSError('connection')
class TestOutbox(unittest.TestCase):
    def test_retry_is_idempotent_and_key_never_persisted(self):
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/'db'; out=Outbox(path); client=Client()
            self.assertFalse(out.send(client,'job','task','sensitive-token','queued'))
            client.fail=False; self.assertTrue(out.send(client,'job','task','sensitive-token','queued'))
            self.assertEqual(client.calls[0][0],client.calls[1][0]); self.assertTrue(out.send(client,'job','task','sensitive-token','queued'))
            self.assertEqual(len(client.calls),2); self.assertNotIn(b'sensitive-token',path.read_bytes())
    def test_reject_changed_task(self):
        with tempfile.TemporaryDirectory() as d:
            out=Outbox(pathlib.Path(d)/'db'); c=Client(); out.send(c,'job','first','token','failed')
            with self.assertRaises(ValueError):out.send(c,'job','second','token','failed')
if __name__=='__main__':unittest.main()
