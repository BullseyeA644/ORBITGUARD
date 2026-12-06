"""Research-only, reproducible feature perturbation benchmark.

No inference about real orbital data; this module does not write to any database,
fetch a provider, change live scoring, or authorize operational action.
"""
from __future__ import annotations

from hashlib import sha256
from time import perf_counter

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import RobustScaler


SEED = 21


def make_controlled_samples(seed=SEED):
    """Byte-for-byte equivalent sample generation to synthetic_benchmark v1."""
    rng = np.random.default_rng(seed)
    a = rng.normal(size=(350, 5))
    a[:, 1] = 0.85 * a[:, 0] + 0.3 * a[:, 1]
    a[:, 2] *= 0.5
    a[:, 4] *= 0.3
    a = np.log1p(np.exp(np.clip(a, -20, 20)))
    train, normal = a[:250], a[250:]
    injected = normal.copy()
    injected[:, 0] += 0.8
    injected[:, 1] -= 0.65
    injected[:, 3] += 0.5
    test = np.vstack((normal, injected))
    labels = np.array([0] * len(normal) + [1] * len(injected))
    return train, test, labels


def _metrics(flags, labels):
    flags = np.asarray(flags, dtype=bool)
    tp = int(np.count_nonzero(flags & (labels == 1)))
    fp = int(np.count_nonzero(flags & (labels == 0)))
    positive = int(np.count_nonzero(labels == 1))
    negative = int(np.count_nonzero(labels == 0))
    return {
        'injected_detected': tp,
        'injected_missed': positive - tp,
        'injected_total': positive,
        'normal_false_alerts': fp,
        'normal_total': negative,
        'recall': round(tp / positive, 3),
        'false_alert_rate': round(fp / negative, 3),
    }


def _fit_score_rules(train, test):
    med = np.median(train, axis=0)
    spread = np.maximum(1.4826 * np.median(np.abs(train - med), axis=0), 0.25)
    train_scores = np.max(np.abs((train - med) / spread), axis=1)
    threshold = max(float(np.quantile(train_scores, .95)), 2.5)
    return np.max(np.abs((test - med) / spread), axis=1) > threshold


def _fit_score_iforest(train, test):
    scaler = RobustScaler().fit(train)
    model = IsolationForest(n_estimators=160, max_samples=min(128, len(train)),
                            random_state=23, contamination='auto', n_jobs=1)
    train_x = np.clip(scaler.transform(train), -100, 100)
    test_x = np.clip(scaler.transform(test), -100, 100)
    model.fit(train_x)
    threshold = np.quantile(-model.score_samples(train_x), .95)
    return -model.score_samples(test_x) > threshold


def _fit_score_lof(train, test):
    scaler = RobustScaler().fit(train)
    train_x = np.clip(scaler.transform(train), -100, 100)
    test_x = np.clip(scaler.transform(test), -100, 100)
    # novelty=True is essential: score_samples must not fit on the held-out test set.
    model = LocalOutlierFactor(n_neighbors=min(20, len(train) - 1), novelty=True,
                               metric='euclidean', contamination='auto', n_jobs=1)
    model.fit(train_x)
    threshold = np.quantile(-model.score_samples(train_x), .95)
    return -model.score_samples(test_x) > threshold


def synthetic_three_method_comparison(seed=SEED):
    """Comparable independent runs; timing is diagnostic, not a benchmark claim."""
    if not isinstance(seed, int) or seed != SEED:
        raise ValueError('Only the validated fixed-seed experiment is supported')
    train, test, labels = make_controlled_samples(seed)
    algorithms = {
        'rules': _fit_score_rules,
        'isolation_forest': _fit_score_iforest,
        'local_outlier_factor': _fit_score_lof,
    }
    results, durations = {}, {}
    for key, fn in algorithms.items():
        start = perf_counter()
        flags = fn(train, test)
        elapsed = (perf_counter() - start) * 1000
        results[key] = _metrics(flags, labels)
        durations[key] = round(elapsed, 2)
    return {
        'schema_version': 'gp_temporal_three_method_benchmark_v1',
        'benchmark': 'controlled_feature_perturbation_only',
        'sample_fingerprint_sha256': sha256(train.tobytes() + test.tobytes() + labels.tobytes()).hexdigest(),
        'synthetic_train_samples': int(len(train)),
        'synthetic_normal_test_samples': int(np.count_nonzero(labels == 0)),
        'synthetic_injected_test_samples': int(np.count_nonzero(labels == 1)),
        'training_is_disjoint_from_test': True,
        'identical_examples_for_all_methods': True,
        'threshold_policy': 'training_only_95th_percentile_scores; rules threshold minimum 2.5',
        'rules': results['rules'],
        'isolation_forest': results['isolation_forest'],
        'local_outlier_factor': results['local_outlier_factor'],
        'single_run_elapsed_ms': durations,
        'timing_note': 'Single process wall-clock fit + scoring; depends on machine, not a stable performance result',
        'real_data_validation': False,
        'ml_proven_better': False,
        'operational_clearance': False,
        'automatic_maneuver_recommendation': False,
        'notes': [
            'Feature-level synthetic injection, not labels from real orbit observations.',
            'LOF is novelty-mode and fitted only on training examples; thresholds use training scores only.',
            'Detected fraction is injection recall, not real-world orbital anomaly accuracy.',
            'No algorithm scores are used by live coordination, Pc, or maneuver decisions.',
        ],
    }
