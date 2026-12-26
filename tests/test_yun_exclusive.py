import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_exclusive import exclusive_wave,efficiency


class TestExclusive(unittest.TestCase):
    def test_parent(self):
        row=dict(JobIDRaw='70',TotalCPU='16:22.307',State='COMPLETED',CPUTimeRAW='15072')
        self.assertAlmostEqual(efficiency([row]),.06517,places=4)
        with self.assertRaises(ValueError):efficiency([row,row])
        with self.assertRaises(ValueError):efficiency([dict(row,JobIDRaw='70.batch')])
        self.assertIsNone(efficiency([]))

    def test_gate(self):
        tasks=[dict(work_key=str(i),priority_level=2,ready_since=i,cpus=1,gpus=0,
                    release='x',mesh_sha256='m',runtime_s=100,cpu_s=99,mem_mib=1024,
                    ready=True,authorized=True,qualified=True,storage_ok=True) for i in range(32)]
        opts=dict(previous_nodes=0,previous_passed=False,available_nodes=8,
                  budget_s=300,node_mib=16384,setup_s=10,wall_s=150)
        self.assertEqual(len(exclusive_wave(tasks,**opts)[0]),16)
        self.assertEqual(exclusive_wave(tasks[:12],**opts),[])
        opts.update(previous_nodes=1)
        self.assertEqual(exclusive_wave(tasks,**opts),[])
        opts.update(previous_passed=True)
        self.assertEqual(len(exclusive_wave(tasks,**opts)),2)
        opts.update(budget_s=299)
        self.assertEqual(exclusive_wave(tasks,**opts),[])
