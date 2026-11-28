"""Select observed points while preserving endpoints and changes of slope."""
import numpy as np


def sample_curve(points, budget):
    """Piecewise-linear approximation using the largest remaining vertical error."""
    if budget is None or len(points) <= budget:
        return list(points)
    if budget < 2:
        raise ValueError("A curve budget must include both endpoints")
    points = sorted(points)
    x, y = np.asarray(points, dtype=float).T
    selected = [0, len(points) - 1]
    while len(selected) < budget:
        deviation = np.abs(y - np.interp(x, x[selected], y[selected]))
        deviation[selected] = -1
        if deviation.max() <= np.finfo(float).eps * max(1, np.max(np.abs(y))):
            # On a straight segment fill the largest remaining x gaps.
            deviation = np.min(np.abs(x[:, None] - x[selected]), axis=1)
            deviation[selected] = -1
        selected.append(int(np.argmax(deviation)))
        selected.sort()
    return [points[i] for i in selected]
