"""Basement walls that stand partly above grade (epsm_rc#150)."""

import pytest

from epsm_core import Building, Footprint
from epsm_core.compiler import _raise_to_grade
from epsm_core.specs import GeometrySpec


def _geometry(above_grade, **options):
    return GeometrySpec.from_footprint(
        Footprint.rectangle(10, 8),
        storeys=2,
        storey_height_m=3,
        basement_depth_m=2.5,
        basement_wall_above_grade_m=above_grade,
        **options,
    )


def test_zero_height_keeps_serialized_geometry():
    plain = GeometrySpec.from_footprint(
        Footprint.rectangle(10, 8), storeys=2, storey_height_m=3, basement_depth_m=2.5
    )
    zero = _geometry(0)
    assert "basement_wall_above_grade_m" not in zero.model_dump()
    assert zero.model_dump_json() == plain.model_dump_json()
    assert _geometry(1.0).model_dump()["basement_wall_above_grade_m"] == 1.0


@pytest.mark.parametrize("height", [2.5, 3.0])
def test_height_must_be_below_basement_depth(height):
    with pytest.raises(ValueError, match="less than its depth"):
        _geometry(height)


def test_height_needs_a_basement():
    with pytest.raises(ValueError, match="needs a basement"):
        GeometrySpec.from_footprint(
            Footprint.rectangle(10, 8),
            storeys=2,
            storey_height_m=3,
            basement_wall_above_grade_m=0.5,
        )


def test_walls_split_at_grade_into_ground_and_outdoor_elements():
    building = Building(preset="illustrative-reference", geometry=_geometry(1.0))
    walls = [e for e in building.elements if e.role.value == "BASEMENT_WALL"]
    buried = [e for e in walls if e.boundary == "Ground"]
    exposed = [e for e in walls if e.boundary == "Outdoors"]
    assert len(buried) == len(exposed) == 4
    assert sum(e.area_m2 for e in buried) == pytest.approx(36 * 1.5)
    assert sum(e.area_m2 for e in exposed) == pytest.approx(36 * 1.0)
    assert all(e.identifier.endswith(".basement_wall_above_grade") for e in exposed)
    assert {e.elevation_m for e in exposed} == {-1.0}


def test_resolved_faces_follow_the_split(synthetic_weather):
    from epsm_core import Weather

    building = Building(preset="illustrative-reference", geometry=_geometry(1.0))
    resolved = building.resolve(Weather.from_epw(synthetic_weather))
    walls = [
        face
        for face in resolved.surfaces
        if face["kind"] == "Wall" and face["zone"].startswith("main_basement")
    ]
    by_boundary = {}
    for face in walls:
        by_boundary.setdefault(face["boundary"], []).append(face)
    assert sum(f["net_area_m2"] for f in by_boundary["Ground"]) == pytest.approx(54)
    assert sum(f["net_area_m2"] for f in by_boundary["Outdoors"]) == pytest.approx(36)
    for face in by_boundary["Outdoors"]:
        heights = [point[2] for point in face["vertices"]]
        assert min(heights) == pytest.approx(-1.0) and max(heights) == pytest.approx(0.0)
        assert face["physical_element_id"].endswith(".basement_wall_above_grade")


def test_energyplus_model_stands_on_grade(energyplus, synthetic_weather):
    from epsm_core import Weather
    from epsm_core.compiler import EnergyPlusCompiler

    building = Building(preset="illustrative-reference", geometry=_geometry(1.0))
    model, report = EnergyPlusCompiler(energyplus).compile(
        building.to_spec(Weather.from_epw(synthetic_weather))
    )
    surfaces = model["BuildingSurface:Detailed"].values()
    outdoor_z = [
        v["vertex_z_coordinate"]
        for s in surfaces
        if s["outside_boundary_condition"] == "Outdoors"
        for v in s["vertices"]
    ]
    foundation_z = [
        v["vertex_z_coordinate"]
        for s in surfaces
        if s["outside_boundary_condition"] == "Foundation"
        for v in s["vertices"]
    ]
    assert min(outdoor_z) == pytest.approx(0.0)
    assert max(foundation_z) == pytest.approx(0.0) and min(foundation_z) == pytest.approx(-1.5)
    assert '"energyplus_vertical_offset_m": 1.0' in report.report_json


def test_raise_to_grade_shifts_every_coordinate():
    model = {
        "BuildingSurface:Detailed": {
            "wall": {"vertices": [{"vertex_x_coordinate": 1, "vertex_z_coordinate": -1.0}]}
        },
        "Shading:Site:Detailed": {"s": {"vertices": [{"vertex_z_coordinate": 0.0}]}},
        "Daylighting:ReferencePoint": {"p": {"z_coordinate_of_reference_point": 0.8}},
    }
    _raise_to_grade(model, 1.0)
    assert model["BuildingSurface:Detailed"]["wall"]["vertices"][0] == {
        "vertex_x_coordinate": 1,
        "vertex_z_coordinate": 0.0,
    }
    assert model["Shading:Site:Detailed"]["s"]["vertices"][0]["vertex_z_coordinate"] == 1.0
    assert model["Daylighting:ReferencePoint"]["p"]["z_coordinate_of_reference_point"] == 1.8


def test_rc_readiness_parity_lists_the_case():
    from epsm_core.parity import READINESS_EXCEPTIONS, parity_buildings

    assert "unconditioned basement with walls above grade" in parity_buildings()
    assert "rc-basement-outdoor-faces" not in {e.key for e in READINESS_EXCEPTIONS}
