import unittest
import numpy as np
from app.services.gp_temporal_lof_comparison import make_controlled_samples, synthetic_three_method_comparison


class ThreeMethodSyntheticBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = synthetic_three_method_comparison()

    def test_same_train_and_test_for_all_three(self):
        out = self.result
        self.assertTrue(out['identical_examples_for_all_methods'])
        self.assertEqual((out['synthetic_train_samples'], out['synthetic_normal_test_samples'],
                          out['synthetic_injected_test_samples']), (250, 100, 100))
        train, test, labels = make_controlled_samples()
        self.assertEqual(train.shape, (250, 5))
        self.assertEqual(test.shape, (200, 5))
        self.assertEqual(int(np.sum(labels)), 100)

    def test_comparison_preserves_legacy_expected_rates(self):
        out = self.result
        self.assertEqual(out['rules']['injected_detected'], 20)
        self.assertEqual(out['isolation_forest']['injected_detected'], 30)
        self.assertEqual(out['rules']['normal_false_alerts'], 3)
        self.assertEqual(out['isolation_forest']['normal_false_alerts'], 4)

    def test_lof_reports_valid_confusion_counts(self):
        s = self.result['local_outlier_factor']
        self.assertEqual(s['injected_detected'] + s['injected_missed'], 100)
        self.assertTrue(0 <= s['normal_false_alerts'] <= 100)

    def test_not_real_operational_assessment(self):
        self.assertFalse(self.result['real_data_validation'])
        self.assertFalse(self.result['ml_proven_better'])
        self.assertFalse(self.result['operational_clearance'])

    def test_scores_stable_between_runs(self):
        second = synthetic_three_method_comparison()
        for key in ('rules', 'isolation_forest', 'local_outlier_factor'):
            self.assertEqual(self.result[key], second[key])
        self.assertEqual(self.result['sample_fingerprint_sha256'], second['sample_fingerprint_sha256'])


if __name__ == '__main__':
    unittest.main()
