"""Facade and wall offsets inset exposed footprint edges and keep facade identity."""

import pytest
from pydantic import ValidationError
from shapely.geometry import Polygon

from epsm_core import Building, Footprint
from epsm_core.specs import GeometrySpec
from epsm_core.offsets import inset_polygon
from epsm_core.pipeline import resolve_geometry
from epsm_core.specs import BuildingPart, PartyWall


def two_parts(**options):
    return GeometrySpec(
        parts=(
            BuildingPart(identifier="a", footprint=Footprint.rectangle(20, 10),
                         storey_elevations_m=(0, 3, 6)),
            BuildingPart(identifier="b", footprint=Footprint(
                exterior=((20, 0), (30, 0), (30, 10), (20, 10))),
                storey_elevations_m=(0, 3)),
        ),
        **options,
    )


def test_rectangle_inset_keeps_facade_ids_and_moves_each_facade():
    plain = GeometrySpec.from_footprint(Footprint.rectangle(10, 8), storeys=2, storey_height_m=3)
    inset = plain.updated(facade_offset_m=0.3, wall_offset_m=0.2)
    assert inset.footprints[0].area_m2 == pytest.approx(9 * 7)
    assert inset.conditioned_floor_area_m2 == pytest.approx(2 * 9 * 7)
    before, after = plain.facades(), inset.facades()
    assert [f.facade_id for f in before] == [f.facade_id for f in after]
    assert sorted(round(f.length_m, 9) for f in after) == [7, 7, 9, 9]
    assert [f.azimuth_deg for f in before] == [f.azimuth_deg for f in after]
    assert after[0].start_m == pytest.approx((0.5, 0.5))


def test_concave_and_courtyard_insets_match_a_mitre_buffer():
    for footprint in (Footprint.l_shape(30, 20, 12, 8), Footprint.courtyard(30, 24, 10, 8)):
        geometry = GeometrySpec.from_footprint(footprint, storeys=1, storey_height_m=3,
                                               facade_offset_m=0.4)
        reference = footprint.polygon.buffer(-0.4, join_style="mitre")
        assert geometry.footprints[0].area_m2 == pytest.approx(reference.area)
        assert geometry.footprints[0].polygon.symmetric_difference(reference).area < 1e-9
        assert [f.facade_id for f in geometry.facades()] == [
            f.facade_id for f in geometry.updated(facade_offset_m=0).facades()]


def test_shared_part_boundary_and_party_walls_stay_in_place():
    geometry = two_parts(facade_offset_m=0.25)
    a, b = (f.polygon for f in geometry.footprints)
    assert a.boundary.intersection(b.boundary).length == pytest.approx(10 - 2 * 0.25)
    assert a.intersection(b).area == pytest.approx(0)
    assert a.bounds[2] == pytest.approx(20) and b.bounds[0] == pytest.approx(20)
    report = resolve_geometry_report(geometry)
    fixed = {f for part in report["parts"] for f in part["fixed_facades"]}
    assert "a.r0.e1" in fixed and "b.r0.e3" in fixed
    party = GeometrySpec.from_footprint(
        Footprint.rectangle(10, 8), storeys=1, storey_height_m=3, facade_offset_m=0.5,
        party_walls=(PartyWall(facade_id="main.r0.e1", neighbor_id="n",
                               neighbor_conditioning="heated", contact_confirmed=True,
                               assumption_source="test"),),
    )
    assert party.footprints[0].polygon.bounds[2] == pytest.approx(10)
    assert party.footprints[0].area_m2 == pytest.approx(9.5 * 7)


def resolve_geometry_report(geometry):
    from epsm_core.footprint_cleanup import prepared_footprints

    return prepared_footprints(geometry)[1]["offsets"]


def test_resolved_thermal_model_uses_inset_footprints(building):
    spec = building.updated(geometry=building.geometry.updated(wall_offset_m=0.2))
    resolved = resolve_geometry(spec)
    floors = [f for f in resolved.graph.surfaces if f.kind == "Floor" and f.boundary != "Surface"]
    assert sum(f.area for f in floors) == pytest.approx(29.6 * 19.6)
    attached = building.updated(geometry=two_parts(facade_offset_m=0.3))
    adjacent = [f for f in resolve_geometry(attached).graph.surfaces
                if f.kind == "Wall" and f.boundary == "Surface"]
    assert adjacent


def test_physical_building_inventory_follows_the_offsets():
    building = Building(preset="illustrative-reference")
    building.geometry = building.geometry.updated(facade_offset_m=0.5)
    ground = next(e for e in building.elements if e.identifier == "main.ground_floor")
    assert ground.area_m2 == pytest.approx(19 * 11)
    assert not building.readiness().unsupported


def test_zero_offsets_are_not_serialized_and_nonzero_ones_round_trip():
    plain = GeometrySpec.from_footprint(Footprint.rectangle(10, 8), storeys=1, storey_height_m=3)
    assert "facade_offset_m" not in plain.model_dump()
    assert "wall_offset_m" not in plain.model_dump_json()
    inset = plain.updated(facade_offset_m=0.3)
    assert inset.model_dump()["facade_offset_m"] == 0.3
    assert GeometrySpec.model_validate_json(inset.model_dump_json()) == inset
    with pytest.raises(ValidationError):
        plain.updated(wall_offset_m=-0.1)


def test_impossible_insets_are_rejected_by_name():
    with pytest.raises(ValueError, match="Part 'main'.*collapses or reverses facade"):
        GeometrySpec.from_footprint(Footprint.rectangle(10, 8), storeys=1, storey_height_m=3,
                                    facade_offset_m=4).footprints
    # Part a's top edge is split at x = 10; only its western half touches part b.
    split = GeometrySpec(parts=(
        BuildingPart(identifier="a", footprint=Footprint(
            exterior=((0, 0), (20, 0), (20, 10), (10, 10), (0, 10))),
            storey_elevations_m=(0, 3)),
        BuildingPart(identifier="b", footprint=Footprint(
            exterior=((0, 10), (10, 10), (10, 16), (0, 16))), storey_elevations_m=(0, 3)),
    ), facade_offset_m=0.2, footprint_cleanup={"enabled": False})
    with pytest.raises(ValueError, match="collinear facades"):
        split.footprints


def test_inset_polygon_moves_only_listed_edges():
    square = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
    moved = inset_polygon(square, {(0, 0): 1.0})
    assert list(moved.exterior.coords)[:-1] == [(0, 1), (4, 1), (4, 4), (0, 4)]


@pytest.mark.energyplus
def test_energyplus_runs_an_attached_building_with_offsets(building, energyplus, tmp_path):
    from epsm_core.runner import EnergyPlusRunner

    spec = building.updated(geometry=two_parts(facade_offset_m=0.3, wall_offset_m=0.15))
    output = EnergyPlusRunner(energyplus).run(spec, tmp_path / "run")
    diagnostics = output.diagnostics
    assert output.scalars["space_heating_demand_kwh"] > 0
    assert diagnostics["severe_count"] == diagnostics["invalid_view_factor_count"] == 0
    assert all(m["approved"] for m in diagnostics["messages"])
