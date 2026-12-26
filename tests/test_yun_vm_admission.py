import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_vm_admission import decide
class Native(unittest.TestCase):
    def test_lifecycle(self):
        s=dict(at=0,identity=True,fresh=True,leases_clear=True,sessions_clear=True,
               solvers_clear=True,background_clear=True,wake_link=True,can_add=True,native_pending=False)
        state={}
        for n in range(10):
            state=decide(dict(s,at=n*60),state)
            self.assertEqual(state['action'],'keep')
        self.assertEqual(decide(dict(s,at=600),state)['action'],'shutdown')
        for k in s.keys()-{'at'}:
            sample=dict(s,at=600);sample.pop(k)
            self.assertEqual(decide(sample,state)['seconds'],0)
        self.assertEqual(decide(dict(s,at=800),state)['seconds'],0)
        self.assertEqual(decide(dict(s,at=600,solvers_clear=False),state)['action'],'keep')
        s.update(managed_off=True,native_pending=True)
        self.assertEqual(decide(s,state)['action'],'drain')
        self.assertEqual(decide(dict(s,restore_ok=True),state)['action'],'wake')
