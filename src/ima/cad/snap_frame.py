"""Checked assembly frame for latch display and measurements."""
import numpy as np
from OCP.Precision import Precision


def unit(axis):
    axis = np.asarray(axis, dtype=float)
    size = np.linalg.norm(axis)
    if axis.shape != (3,) or not np.isfinite(size) or size < 1e-10:
        raise ValueError('卡扣方向无效，请复核挡面')
    return axis / size


def latch_axes(pair):
    x, n = unit(pair.depth_axis), unit(pair.normal)
    z = unit(np.cross(x, n))
    tangent = x - n * (n @ x)
    if tangent @ x <= 1e-12:
        raise ValueError('卡扣方向与挡面法线过于接近')
    return x, np.cross(z, x), z, n, tangent / (tangent @ x)


def cut_size(pair, scale):
    if not np.isfinite([scale, pair.width, pair.depth, pair.gap]).all():
        raise ValueError('剖切参数无效')
    radius = max(2.7, 2.5*pair.depth, 4*pair.gap)*scale
    sizes = (2*radius, 2*radius, min(radius*.65, pair.width*.45))
    if not np.isfinite(sizes).all() or min(sizes) <= Precision.Confusion_s():
        raise ValueError('剖切范围或卡扣宽度过小')
    return radius, sizes
