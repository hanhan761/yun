import pathlib, sys, tempfile, threading, unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
from yun_website_queue import Queue,QueueError

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.q=Queue(pathlib.Path(self.tmp.name)/'q.sqlite')
    def test_fifo_and_resource_isolation(self):
        a=self.q.enqueue('host-a',{}); b=self.q.enqueue('host-a',{}); c=self.q.enqueue('host-b',{})
        self.assertFalse(self.q.claim(b,'b')); self.assertTrue(self.q.claim(a,'a')); self.assertTrue(self.q.claim(c,'c'))
        for x,y in [('claimed','preparing'),('preparing','activating'),('activating','verifying'),('verifying','succeeded')]: self.q.transition(a,'a',x,y)
        self.assertTrue(self.q.claim(b,'b'))
    def test_slow_build_does_not_block_ready_release(self):
        slow=self.q.enqueue('host',{}); fast=self.q.enqueue('host',{})
        self.assertTrue(self.q.begin_build(slow)); self.assertTrue(self.q.claim(fast,'fast'))
        self.q.finish_build(slow,True); self.assertFalse(self.q.claim(slow,'slow'))
        for a,b in [('claimed','preparing'),('preparing','activating'),('activating','verifying'),('verifying','succeeded')]: self.q.transition(fast,'fast',a,b)
        self.assertTrue(self.q.claim(slow,'slow'))
    def test_failed_build_does_not_block_others(self):
        first=self.q.enqueue('host',{}); second=self.q.enqueue('host',{})
        self.q.begin_build(first); self.q.finish_build(first,False)
        self.assertTrue(self.q.claim(second,'second')); self.assertEqual(self.q.status(first)['phase'],'failed')
    def test_one_concurrent_claim(self):
        a=self.q.enqueue('host',{}); wins=[]
        def run(owner): wins.append(self.q.claim(a,owner))
        threads=[threading.Thread(target=run,args=(str(i),)) for i in range(8)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(sum(wins),1)
    def test_uncertain_blocks_and_cannot_be_cancelled(self):
        a=self.q.enqueue('host',{}); b=self.q.enqueue('host',{}); self.assertTrue(self.q.claim(a,'a'))
        self.q.transition(a,'a','claimed','uncertain'); self.assertFalse(self.q.claim(b,'b')); self.assertFalse(self.q.cancel(a))
    def test_cannot_skip_phase_or_use_wrong_owner(self):
        a=self.q.enqueue('host',{}); self.q.claim(a,'a')
        with self.assertRaises(QueueError): self.q.transition(a,'a','claimed','succeeded')
        with self.assertRaises(QueueError): self.q.transition(a,'other','claimed','preparing')
    def test_timeout_unblocks_next(self):
        a=self.q.enqueue('host',{},0); b=self.q.enqueue('host',{})
        self.assertTrue(self.q.claim(b,'b')); self.assertEqual(self.q.status(a)['phase'],'timed_out')

if __name__=='__main__': unittest.main()
