"""Parametric T, H and courtyard footprint constructors (#99)."""

import math

import numpy as np
import pytest
from shapely.geometry import Polygon

from epsm_core import Footprint


def test_t_shape_layout():
    footprint = Footprint.t_shape(20, 15, 8, 6)
    assert footprint.exterior == (
        (6, 0), (14, 0), (14, 9), (20, 9), (20, 15), (0, 15), (0, 9), (6, 9)
    )
    assert footprint.holes == ()
    assert footprint.area_m2 == 192
    assert footprint.perimeter_m == 70
    assert footprint.polygon.exterior.is_ccw


def test_h_shape_layout():
    footprint = Footprint.h_shape(30, 20, 8, 6)
    assert len(footprint.exterior) == 12
    assert footprint.holes == ()
    assert footprint.area_m2 == 404
    assert footprint.perimeter_m == 128
    assert footprint.polygon.exterior.is_ccw
    # Bridge is centred in Y between the wings.
    assert footprint.polygon.contains(Polygon([(8, 7), (22, 7), (22, 13), (8, 13)]).buffer(-1e-9))
    assert not footprint.polygon.intersects(Polygon([(9, 0), (21, 0), (21, 6.9), (9, 6.9)]))


def test_courtyard_layout():
    footprint = Footprint.courtyard(30, 20, 10, 6)
    assert footprint.exterior == ((0, 0), (30, 0), (30, 20), (0, 20))
    assert footprint.holes == (((10, 7), (10, 13), (20, 13), (20, 7)),)
    assert footprint.area_m2 == 540
    assert footprint.perimeter_m == 132
    assert footprint.polygon.exterior.is_ccw
    assert not footprint.polygon.interiors[0].is_ccw


def test_constructors_accept_numpy_scalars_and_scale():
    footprint = Footprint.t_shape(np.float64(20), np.int64(15), 8, 6)
    assert footprint.area_m2 == 192
    assert Footprint.courtyard(30, 20, 10, 6).scaled_to_area(1080).area_m2 == pytest.approx(1080)


@pytest.mark.parametrize(
    "constructor,args,match",
    [
        ("t_shape", (20, 15, 20, 6), "stem_width_m"),
        ("t_shape", (20, 15, 25, 6), "stem_width_m"),
        ("t_shape", (20, 15, 8, 15), "crossbar_depth_m"),
        ("t_shape", (0, 15, 8, 6), "length_m"),
        ("h_shape", (30, 20, 15, 6), "wing_width_m"),
        ("h_shape", (30, 20, 8, 20), "bridge_depth_m"),
        ("h_shape", (30, -20, 8, 6), "width_m"),
        ("courtyard", (30, 20, 30, 6), "courtyard_length_m"),
        ("courtyard", (30, 20, 10, 20), "courtyard_width_m"),
        ("courtyard", (30, 20, 10, math.nan), "courtyard_width_m"),
        ("courtyard", (30, math.inf, 10, 6), "width_m"),
        ("t_shape", (True, 15, 8, 6), "length_m"),
        ("h_shape", ("30", 20, 8, 6), "length_m"),
        ("courtyard", (30, 20, None, 6), "courtyard_length_m"),
    ],
)
def test_invalid_dimensions_name_the_parameter(constructor, args, match):
    with pytest.raises(ValueError, match=match):
        getattr(Footprint, constructor)(*args)
