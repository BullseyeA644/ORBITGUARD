from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
import unittest
HERE=Path(__file__).resolve().parents[1]
spec=spec_from_file_location('socrates_reference_v1',HERE/'tools'/'socrates_reference_v1.py')
m=module_from_spec(spec); spec.loader.exec_module(m)
CSV=('NORAD_CAT_ID_1,OBJECT_NAME_1,DSE_1,NORAD_CAT_ID_2,OBJECT_NAME_2,DSE_2,TCA,TCA_RANGE,TCA_RELATIVE_SPEED,MAX_PROB,DILUTION\n'
     '66947,STARLINK-36089,3.179,100494,STARLINK-37497,2.975,2026-11-16 06:37:53.845,0.011,7.176,1.000E+00,0.000\n').encode()
class Tests(unittest.TestCase):
 def test_parse(self):
  r=m.parse_csv(CSV); self.assertEqual(r[0]['norad_ids'],[66947,100494]); self.assertEqual(r[0]['reference_miss_distance_km'],.011)
 def test_report_no_validation_claim(self):
  r=m.create_report(CSV,'2026-11-15T00:00:00Z','test'); self.assertEqual(r['comparison_status'],'NOT_VALIDATED'); self.assertEqual(len(r['raw_sha256']),64)
 def test_missing_schema(self):
  with self.assertRaises(ValueError): m.parse_csv(b'foo,bar\n1,2\n')
 def test_invalid_pair(self):
  with self.assertRaises(ValueError): m.parse_csv(CSV.replace(b'100494',b'66947'))
 def test_negative_distance(self):
  with self.assertRaises(ValueError): m.parse_csv(CSV.replace(b'0.011',b'-0.011'))
if __name__=='__main__': unittest.main()
