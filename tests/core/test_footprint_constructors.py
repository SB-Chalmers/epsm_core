"""Parametric T, H and courtyard footprint constructors (#99) and minimum sections (#100)."""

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


# Minimum section thickness (#100). Each row gives arguments that leave exactly one section
# at 1 m, the same arguments with that section 1 cm thinner, and the label in the error.
SECTION_CASES = [
    ("l_shape", (30, 20, 1, 10), (30, 20, 0.99, 10), "cut_length_m"),
    ("l_shape", (30, 20, 10, 1), (30, 20, 10, 0.99), "cut_width_m"),
    ("l_shape", (30, 20, 29, 10), (30, 20, 29.01, 10), r"wing \(length_m - cut_length_m\)"),
    ("l_shape", (30, 20, 10, 19), (30, 20, 10, 19.01), r"wing \(width_m - cut_width_m\)"),
    ("u_shape", (30, 20, 1, 10), (30, 20, 0.99, 10), "notch_length_m"),
    ("u_shape", (30, 20, 10, 1), (30, 20, 10, 0.99), "notch_depth_m"),
    ("u_shape", (30, 20, 28, 10), (30, 20, 28.02, 10), "side wing"),
    ("u_shape", (30, 20, 10, 19), (30, 20, 10, 19.01), "base"),
    ("t_shape", (20, 15, 1, 6), (20, 15, 0.99, 6), "stem_width_m"),
    ("t_shape", (20, 15, 8, 1), (20, 15, 8, 0.99), "crossbar_depth_m"),
    ("t_shape", (20, 15, 8, 14), (20, 15, 8, 14.01), "stem length"),
    ("t_shape", (20, 15, 18, 6), (20, 15, 18.02, 6), "overhang"),
    ("h_shape", (30, 20, 1, 6), (30, 20, 0.99, 6), "wing_width_m"),
    ("h_shape", (30, 20, 8, 1), (30, 20, 8, 0.99), "bridge_depth_m"),
    ("h_shape", (30, 20, 14.5, 6), (30, 20, 14.505, 6), "bridge span"),
    ("h_shape", (30, 20, 8, 18), (30, 20, 8, 18.02), "recess"),
    ("courtyard", (30, 20, 1, 6), (30, 20, 0.99, 6), "courtyard_length_m"),
    ("courtyard", (30, 20, 10, 1), (30, 20, 10, 0.99), "courtyard_width_m"),
    ("courtyard", (30, 20, 28, 6), (30, 20, 28.02, 6), r"wall \(\(length_m - courtyard_length_m"),
    ("courtyard", (30, 20, 10, 18), (30, 20, 10, 18.02), r"wall \(\(width_m - courtyard_width_m"),
]


@pytest.mark.parametrize("constructor,at_limit,too_thin,label", SECTION_CASES)
def test_min_section_boundary(constructor, at_limit, too_thin, label):
    build = getattr(Footprint, constructor)
    assert build(*at_limit).area_m2 > 0
    with pytest.raises(ValueError, match=rf"{label}.* thinner than min_section_m \(1 m\)"):
        build(*too_thin)
    # A smaller limit accepts the same section.
    assert build(*too_thin, min_section_m=0.5).area_m2 > 0


@pytest.mark.parametrize("constructor,at_limit,too_thin,label", SECTION_CASES)
def test_zero_min_section_keeps_strict_fit(constructor, at_limit, too_thin, label):
    # min_section_m=0 only requires the inner section to fit strictly inside the outer one.
    build = getattr(Footprint, constructor)
    assert build(*too_thin, min_section_m=0).area_m2 > 0


@pytest.mark.parametrize(
    "constructor,args",
    [
        ("l_shape", (30, 20, 30, 10)),
        ("u_shape", (30, 20, 30, 10)),
        ("t_shape", (20, 15, 20, 6)),
        ("h_shape", (30, 20, 15, 6)),
        ("courtyard", (30, 20, 10, 20)),
    ],
)
def test_zero_min_section_still_rejects_sections_that_do_not_fit(constructor, args):
    with pytest.raises(ValueError, match="must be smaller than"):
        getattr(Footprint, constructor)(*args, min_section_m=0)


def test_issue_example_thin_u_wings_are_rejected():
    with pytest.raises(ValueError, match=r"side wing .* is 0.001 m"):
        Footprint.u_shape(30, 20, 29.998, 10)
    assert Footprint.u_shape(30, 20, 29.998, 10, min_section_m=0).area_m2 == pytest.approx(300.02)


def test_section_at_limit_survives_float_rounding():
    # 2.3 - 1.3 and (3.3 - 1.3) / 2 both round to just under 1.0; both are 1 m sections.
    assert 2.3 - 1.3 < 1 and (3.3 - 1.3) / 2 < 1
    assert Footprint.l_shape(2.3, 5, 1.3, 2).area_m2 > 0
    assert Footprint.courtyard(3.3, 5, 1.3, 2).area_m2 > 0


@pytest.mark.parametrize("value", [-0.1, math.nan, math.inf, True, "1"])
def test_invalid_min_section_is_rejected(value):
    with pytest.raises(ValueError, match="min_section_m"):
        Footprint.t_shape(20, 15, 8, 6, min_section_m=value)


def test_min_section_is_keyword_only():
    with pytest.raises(TypeError):
        Footprint.courtyard(30, 20, 10, 6, 1.0)
