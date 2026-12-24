"""Synthetic receipts exercise the offline-vs-native lake classifier."""
from types import SimpleNamespace
import unittest
from compare_native_water import water_audit


class WaterAuditTest(unittest.TestCase):
    def audit(self, grid):
        width=len(grid[0])
        lines=['Map Script: [CCB_WATER] '+str(i)+' '+row for i,row in enumerate(grid)]
        mock=SimpleNamespace(width=width,height=len(grid),starts={('major',0):width})
        return water_audit(mock,lines)

    def test_threshold(self):
        d=self.audit(['L'*9+'...', '.'*12, 'S'*10+'..'])
        self.assertEqual((d['lake'],d['sea'],d['mismatches']),(9,10,0))
        self.assertEqual(d['coastal_seats'],[0])

    def test_wrong_flags(self):
        d=self.audit(['S'*9+'...', '.'*12, 'L'*10+'..'])
        self.assertEqual(d['mismatches'],19)

    def test_wrap_and_parity(self):
        d=self.audit(['L...L','...L.','...L.'])
        self.assertEqual(d['areas'],{4:1})
        self.assertEqual(d['coastal_seats'],[])

    def test_truncated(self):
        with self.assertRaises(ValueError):
            self.audit(['....','...'])


if __name__=='__main__':
    unittest.main()
