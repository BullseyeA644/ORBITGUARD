"""Strict, synthetic-only statistical consistency for independent state estimates.

Two-sample Mahalanobis consistency under explicit independent Gaussian errors:
  innovation covariance = P_A + P_B
This is not valid for unknown cross-correlations. Position-only 3x3 example;
no orbit fit or operational screening capability is implied.
"""
import numpy as np
from scipy.stats import chi2


def compare_independent_positions(*, a_m, b_m, covariance_a_m2, covariance_b_m2,
                                  independent_errors_assumed: bool, same_epoch: bool,
                                  same_frame: bool, frame: str, evidence: str) -> dict:
    if not independent_errors_assumed:
        raise ValueError("Explicit independent-Gaussian-error assumption is required; unknown correlations are unsupported")
    if not same_epoch or not same_frame or frame != 'GCRS':
        raise ValueError("Positions must share a verified epoch and GCRS reference frame")
    if not evidence or 'synthetic' not in evidence.lower():
        raise ValueError("Explicit synthetic covariance provenance required")
    a, b = np.asarray(a_m, dtype=float), np.asarray(b_m, dtype=float)
    if a.shape != (3,) or b.shape != (3,) or not np.all(np.isfinite(a)) or not np.all(np.isfinite(b)):
        raise ValueError("Both position vectors must contain three finite values")
    mats = []
    for matrix in (covariance_a_m2, covariance_b_m2):
        m = np.asarray(matrix, dtype=float)
        if m.shape != (3, 3) or not np.all(np.isfinite(m)):
            raise ValueError("Each covariance must be a finite 3x3 matrix")
        if not np.allclose(m, m.T, atol=1e-9, rtol=1e-10):
            raise ValueError("Covariance must be symmetric")
        m = 0.5 * (m + m.T)
        if np.min(np.linalg.eigvalsh(m)) <= 0:
            raise ValueError("Each covariance must be positive definite")
        mats.append(m)
    combined = mats[0] + mats[1]
    residual = a - b
    d2 = float(residual @ np.linalg.solve(combined, residual))
    p_tail = float(chi2.sf(d2, df=3))
    return {
        "schema_version": "synthetic_independent_position_consistency_v1",
        "mahalanobis_distance": round(float(np.sqrt(d2)), 8),
        "squared_mahalanobis_distance": round(d2, 8),
        "chi_square_degrees_of_freedom": 3,
        "chi_square_upper_tail_p_value": p_tail,
        "consistent_at_95_percent": bool(d2 <= float(chi2.ppf(.95, df=3))),
        "reference_frame": "GCRS", "position_residual_m": residual.tolist(),
        "assumed_independent_gaussian_errors": True,
        "covariance_source": evidence,
        "data_is_synthetic": True, "real_source_independence_verified": False,
        "operational_clearance": False, "automatic_maneuver_recommendation": False,
        "interpretation": "Illustrative statistical consistency under explicit synthetic independent Gaussian assumptions; p-value is not collision probability",
    }
