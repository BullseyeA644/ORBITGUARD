"""Offline checks for presentation grouping. No provider calls."""
import unittest
from app.services.screening_review import summarize_screening
from app.services.real_adaptive_screening import ALLOWED_HORIZONS_MINUTES, screen_real_station_catalog_adaptive

class ScreeningReviewTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(object_a_norad_id=1, object_b_norad_id=2, flagged_for_review=True,
                 excluded_from_independent_review=True, association_status='provider_reported_associated'),
            dict(object_a_norad_id=3, object_b_norad_id=4, flagged_for_review=True,
                 excluded_from_independent_review=False, association_status='unverified_possible_shared_orbit'),
            dict(object_a_norad_id=5, object_b_norad_id=6, flagged_for_review=True,
                 excluded_from_independent_review=False, association_status='independent_or_unknown',
                 needs_window_extension=True),
            dict(object_a_norad_id=7, object_b_norad_id=8, flagged_for_review=False,
                 excluded_from_independent_review=False, association_status='independent_or_unknown',
                 shared_gp_solution=True),
        ]
    def test_independent_alerts_exclude_associated_and_unverified(self):
        out = summarize_screening(dict(mode='real_gp_sgp4_screening', duration_minutes=15,
                                      pairs_screened=153, pair_results=self.rows))
        self.assertEqual(len(out['independent_geometric_candidates_in_returned_sample']),1)
        self.assertEqual(out['independent_geometric_candidates_in_returned_sample'][0]['object_a_norad_id'],5)
    def test_verified_associated_retained_in_audit(self):
        out=summarize_screening(dict(pairs_screened=4,pair_results=self.rows))
        self.assertEqual(len(out['excluded_provider_associated_in_returned_sample']),1)
    def test_uncertain_gp_remains_auditable(self):
        out=summarize_screening(dict(pairs_screened=4,pair_results=self.rows))
        self.assertEqual(len(out['unverified_shared_orbit_or_discrepancy_in_returned_sample']),2)
    def test_partial_response_is_disclosed(self):
        out=summarize_screening(dict(pairs_screened=153,pair_results=self.rows))
        self.assertTrue(out['pair_results_are_truncated'])
        self.assertEqual(out['pairs_screened_total'],153)
    def test_boundary_retained(self):
        out=summarize_screening(dict(pairs_screened=4,pair_results=self.rows))
        self.assertEqual(len(out['unresolved_window_boundary_in_returned_sample']),1)
    def test_horizon_restricted(self):
        self.assertEqual(ALLOWED_HORIZONS_MINUTES,(60,90,180))
        for v in [1,15,24,1440,'60',True]:
            with self.assertRaises(ValueError):
                screen_real_station_catalog_adaptive(horizon_minutes=v)

if __name__ == '__main__': unittest.main()
