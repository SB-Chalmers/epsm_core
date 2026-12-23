"""The advice readiness gives for a footprint that needs cleaning works."""

from shapely.geometry import Polygon

from epsm_core import Building
from epsm_core.specs import FootprintCleanupSpec

OUTLINE = Polygon([(0, 0), (15, 0.005), (30, 0), (30, 12), (0, 12)])


def footprint_advice(polygon, **changes):
    building = Building.from_footprint(polygon, storeys=2, storey_height_m=3)
    if changes:
        building.geometry = building.geometry.updated(**changes)
    return [item for item in building.readiness().unsupported if "footprint" in item]


def test_both_suggested_fixes_clear_the_message():
    (advice,) = footprint_advice(OUTLINE)
    assert "points nearly in line" in advice
    assert "polygon.simplify(0.02)" in advice
    assert "FootprintCleanupSpec(enabled=False)" in advice
    assert footprint_advice(OUTLINE.simplify(0.02)) == []
    assert footprint_advice(OUTLINE, footprint_cleanup=FootprintCleanupSpec(enabled=False)) == []
