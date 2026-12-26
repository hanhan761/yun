import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_sizing import pilot_mib


class Pilot(unittest.TestCase):
    def setUp(self):
        self.rows = {h: [[h, str(i), 500, '3.11', 1] for i in range(5)] for h in ('a', 'b')}
        self.ref = dict(a=4096, b=4096)

    def test_worst_platform_and_rounding(self):
        self.assertEqual(pilot_mib(4096, 1, self.rows, self.ref), 3072)
        self.rows['b'][3][2] = 2800
        self.assertEqual(pilot_mib(4096, 1, self.rows, self.ref), 3584)
        self.ref['b'] = 3700
        self.assertEqual(pilot_mib(4096, 1, self.rows, self.ref), 4096)

    def test_veto(self):
        for index, value in [(1,'1'),(2,True),(2,0),(3,'3.12'),(4,2),(4,True)]:
            self.setUp()
            self.rows['b'][0][index] = value
            self.assertEqual(pilot_mib(4096, 1, self.rows), 4096)
        self.setUp()
        self.assertEqual(pilot_mib(4096, 1, self.rows, {'a':4096}), 4096)
        self.rows['a'].pop()
        self.assertEqual(pilot_mib(4096, 1, self.rows), 4096)
