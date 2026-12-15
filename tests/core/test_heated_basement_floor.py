"""The floor over a heated basement is an internal floor, not a second slab (core#158)."""

import pytest
from epsm_data.domain.enums import BuildingElement as Role

from epsm_core import Building, Footprint, Weather
from epsm_core.specs import GeometrySpec, RoofSpec, ZoningSpec
from epsm_core.building_adapter import thermal_construction


def house(heated):
    return Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
        Footprint.rectangle(10, 8), storeys=2, storey_height_m=3,
        roof=RoofSpec(shape="flat"), basement_depth_m=2.4, basement_conditioned=heated))


def ground_level_floor(building):
    return next(e for e in building.elements if e.identifier == "main.ground_floor")


def test_floor_over_heated_basement_uses_the_intermediate_floor():
    building = house(heated=True)
    floor = ground_level_floor(building)
    assert floor.role == Role.INTERMEDIATE_FLOOR and floor.boundary == "Internal"
    assert floor.construction == building.construction_set.elements[Role.INTERMEDIATE_FLOOR]


def test_floor_over_unheated_basement_stays_the_cellar_ceiling():
    floor = ground_level_floor(house(heated=False))
    assert floor.role == Role.GROUND_FLOOR and floor.boundary == "Internal"


def test_heated_basement_inventory_counts_one_ground_slab():
    building = house(heated=True)
    slab = building.construction_set.elements[Role.GROUND_FLOOR]
    slab_rows = {e.identifier for e in building.elements if e.construction == slab}
    assert slab_rows == {"main.basement_floor"}
    counted = {q.element_id for q in building.quantities()}
    assert "main.ground_floor" in counted
    floor_area = ground_level_floor(building).area_m2
    slab_area = sum(e.area_m2 for e in building.elements if e.role == Role.GROUND_FLOOR)
    assert slab_area == pytest.approx(floor_area)


def test_compiled_ground_level_faces_use_the_intermediate_floor(synthetic_weather):
    building = house(heated=True)
    spec = building.to_spec(Weather.from_epw(synthetic_weather))
    expected = thermal_construction(building.construction_set.elements[Role.INTERMEDIATE_FLOOR])
    slab = thermal_construction(building.construction_set.elements[Role.GROUND_FLOOR])
    from epsm_core.pipeline import resolve_geometry

    resolved = resolve_geometry(spec, panelize=bool(spec.surface_constructions))
    ground_level = [face.name for face in resolved.graph.surfaces
                    if face.kind in {"Floor", "Ceiling"}
                    and {round(v[2], 6) for v in face.vertices} == {0.0}]
    assert ground_level
    for name in ground_level:
        assembly = spec.surface_constructions.get(name) or spec.envelope.intermediate_floor
        assert assembly == expected
        assert assembly != slab


@pytest.mark.parametrize("heated", [True, False])
def test_heating_the_basement_later_updates_the_floor_construction(heated):
    building = house(heated=not heated)
    building.geometry = building.geometry.updated(basement_conditioned=heated)
    floor = ground_level_floor(building)
    role = Role.INTERMEDIATE_FLOOR if heated else Role.GROUND_FLOOR
    assert floor.role == role
    assert floor.construction == building.construction_set.elements[role]


def test_a_geometry_change_keeps_an_element_construction_of_the_same_role():
    building = house(heated=True)
    slab = building.construction_set.elements[Role.GROUND_FLOOR]
    floor = slab.with_changes(application=Role.INTERMEDIATE_FLOOR, components=tuple(
        component.with_changes(application=Role.INTERMEDIATE_FLOOR)
        for component in slab.components))
    building.assign_construction(floor, element_ids=("main.ground_floor",))
    building.geometry = building.geometry.updated(zoning=ZoningSpec(mode="whole_building"))
    assert ground_level_floor(building).construction == floor
