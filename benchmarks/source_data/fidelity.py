"""Full-curve diagnostics on a prediction-independent cycle grid."""
import numpy as np

from libs.figure.curve_sampling import sample_curve


def _single_valued(points):
    xy = sorted(set(map(tuple, points)))
    if len(xy) < 2 or any(a[0] == b[0] for a, b in zip(xy, xy[1:])):
        return None
    return np.array(xy, dtype=float).T


def fidelity(gt, pred, visible=None):
    reference = _single_valued(gt)
    measured = _single_valued(pred)
    if reference is None or measured is None:
        return {"status": "insufficient_or_multivalued"}
    x, y = reference
    lo, hi = x[0], x[-1]
    if visible is not None:
        lo, hi = max(lo, visible[0]), min(hi, visible[1])
    if hi <= lo:
        return {"status": "no_visible_reference"}
    grid = np.linspace(lo, hi, 101)
    truth = np.interp(grid, x, y)
    # Both sides of abrupt changes on the authors' own grid. The amplitude
    # criterion rejects small noise on near-flat curves.
    xi = np.unique(np.r_[lo, x[(x > lo) & (x < hi)], hi])
    yi = np.interp(xi, x, y)
    jumps = np.abs(np.diff(yi))
    amplitude = max(np.ptp(yi), np.max(np.abs(yi)) * .1, 1e-9)
    changes = np.flatnonzero(jumps > max(.05 * amplitude, 3 * np.median(jumps)))
    transition_x = np.unique(np.r_[xi[changes], xi[changes+1]])
    modes = {}
    for name, budget in (("6", 6), ("24", 24), ("all", None)):
        px, py = np.array(sample_curve(list(zip(*measured)), budget)).T
        covered = (grid >= px[0]) & (grid <= px[-1])
        delta = np.abs(np.interp(grid, px, py) - truth)
        valid = covered & (np.abs(truth) > 1e-9)
        near = covered & (np.abs(truth) <= .01 * np.max(np.abs(yi)))
        tx = transition_x[(transition_x >= px[0]) & (transition_x <= px[-1])]
        modes[name] = {
            "points": len(px), "grid_coverage": float(np.mean(covered)),
            "grid_mae": float(delta[covered].mean()) if covered.any() else None,
            "grid_mape": float(np.mean(delta[valid] / np.abs(truth[valid])) * 100) if valid.any() else None,
            "initial_abs": float(delta[0]) if covered[0] else None,
            "final_abs": float(delta[-1]) if covered[-1] else None,
            "near_zero_mae": float(delta[near].mean()) if near.any() else None,
            "transition_mae": float(np.abs(np.interp(tx, px, py)-np.interp(tx, x, y)).mean()) if len(tx) else None,
            "transition_count": len(transition_x), "transition_covered": len(tx),
        }
    return {"status": "ok", "range": [float(lo), float(hi)],
            "extent_source": "reviewed_axis" if visible is not None else "workbook_extent", "samples": modes}
