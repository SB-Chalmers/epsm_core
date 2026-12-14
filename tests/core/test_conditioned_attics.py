"""Conditioned attics: heated rooms under insulated pitched roofs."""

import pytest
from pydantic import ValidationError

from epsm_core import Building
from epsm_core.pipeline import resolve_geometry
from epsm_core.specs import RoofSpec, ZoningSpec

HEATED = RoofSpec(shape="gable", pitch_deg=35, topology="conditioned_attic")


def test_roof_spec_accepts_conditioned_attics_only_under_pitched_roofs():
    assert HEATED.has_attic and RoofSpec(shape="gable").has_attic
    assert not RoofSpec().has_attic
    with pytest.raises(ValidationError, match="needs a pitched roof"):
        RoofSpec(topology="conditioned_attic")
    with pytest.raises(ValidationError, match="cold_attic or conditioned_attic"):
        RoofSpec(shape="hip", topology="compact")


def heated(building, mode="per_storey"):
    geometry = building.geometry.updated(roof=HEATED, zoning=ZoningSpec(mode=mode))
    return building.updated(geometry=geometry)


def test_attic_zone_is_conditioned_with_an_insulated_envelope(building):
    resolved = resolve_geometry(heated(building))
    graph = resolved.graph
    attic = [f for f in graph.surfaces if f.cell_kind == "attic"]
    zone = graph.zones[attic[0].zone]
    assert zone["conditioned"]
    roles = {(f.kind, f.boundary): f.construction for f in attic}
    assert roles[("Roof", "Outdoors")] == "top"
    assert roles[("Wall", "Outdoors")] == "wall"
    assert roles[("Floor", "Surface")].startswith("intermediate_floor")
    assert "weather_shell" not in {f.construction for f in graph.surfaces}
    cold = resolve_geometry(building.updated(geometry=building.geometry.updated(
        roof=RoofSpec(shape="gable", pitch_deg=35))))
    cold_attic = [f for f in cold.graph.surfaces if f.cell_kind == "attic"]
    assert not cold.graph.zones[cold_attic[0].zone]["conditioned"]
    assert {f.construction for f in cold_attic if f.kind == "Roof"} == {"weather_shell"}
    # Same shell geometry and volume either way.
    assert zone["volume_m3"] == pytest.approx(cold.graph.zones[cold_attic[0].zone]["volume_m3"])


def test_whole_building_zone_includes_the_attic_shell_volume(building):
    spec = heated(building, "whole_building")
    graph = resolve_geometry(spec).graph
    conditioned = [z for z in graph.zones.values() if z["conditioned"]]
    assert len(conditioned) == 1
    assert conditioned[0]["volume_m3"] == pytest.approx(spec.geometry.conditioned_volume_m3)
    assert spec.geometry.conditioned_floor_area_m2 == pytest.approx(4 * 30 * 20)
    shell = spec.geometry.conditioned_volume_m3 - 30 * 20 * 8.4
    # Gable over 30 x 20 m: ridge along the long side, rise 10 tan(35 deg).
    assert shell == pytest.approx(30 * 20 * 10 * 0.7002075382 / 2, rel=0.02)


def test_physical_building_replaces_the_ceiling_with_an_intermediate_floor():
    building = Building(preset="illustrative-reference")
    building.geometry = building.geometry.updated(roof=HEATED)
    ids = {e.identifier: e for e in building.elements}
    assert "main.top" not in ids
    floor = ids["main.floor.8.4"]
    assert floor.role.name == "INTERMEDIATE_FLOOR" and floor.boundary == "Internal"
    assert ids["main.roof"].role.name == "ROOF"
    assert not building.readiness(engine="energyplus").unsupported
    assert any("conditioned attics" in item
               for item in building.readiness(engine="epsm_rc").unsupported)


@pytest.mark.energyplus
@pytest.mark.parametrize("mode", ["per_storey", "whole_building"])
def test_energyplus_runs_a_conditioned_attic(building, energyplus, tmp_path, mode):
    from epsm_core.runner import EnergyPlusRunner

    output = EnergyPlusRunner(energyplus).run(heated(building, mode), tmp_path / mode)
    diagnostics = output.diagnostics
    assert output.scalars["space_heating_demand_kwh"] > 0
    assert diagnostics["severe_count"] == diagnostics["invalid_view_factor_count"] == 0
    assert all(m["approved"] for m in diagnostics["messages"])
