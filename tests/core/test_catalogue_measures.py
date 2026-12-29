"""Catalogue renovation candidates applied through Building.renovate with geometric quantities."""

import json
import math

import pytest
from epsm_data import Catalogue, RenovationCatalogue
from epsm_data.domain.enums import BuildingElement as Role

from epsm_core import Building, BuildingSnapshot, Footprint, Weather
from epsm_core.specs import GeometrySpec
from epsm_core.measures import apply_candidates, resolve_candidate, ventilation_drivers
from epsm_core.specs.geometry import RoofSpec


@pytest.fixture(scope="module")
def library():
    return Catalogue.load()


@pytest.fixture(scope="module")
def renovations(library):
    return RenovationCatalogue.load(library)


def building(library, *, ventilation="S"):
    result = Building(
        preset="illustrative-reference",
        construction_set=library.get("mf_se02", state="existing").construction_set,
        geometry=GeometrySpec.from_footprint(Footprint.rectangle(30, 12), storeys=4,
                                             storey_height_m=2.8, basement_depth_m=2.4,
                                             basement_conditioned=True))
    result.hvac = result.hvac.with_changes(airflow=result.hvac.airflow.model_dump() | {
        "topology": ventilation, "mechanical_vent_l_s_m2": 0.0 if ventilation == "S" else 0.35,
        "natural_exchange_ach": 0.5 if ventilation == "S" else 0.0,
        "sensible_recovery_effectiveness": 0.0})
    return result


def test_insulation_adds_layers_and_keeps_existing_occurrences(library, renovations):
    base = building(library)
    candidate = renovations.get("insulate_wall.stone_wool_200")
    child = apply_candidates(base, candidate)
    walls = [e for e in base.elements if e.role == Role.EXT_WALL and e.boundary == "Outdoors"]
    stage = child.stages[0]
    flows = stage.material_flows
    assert not flows.removed
    assert {q.element_id for q in flows.installed} == {e.identifier for e in walls}
    renovated = {e.identifier: e for e in child.elements}
    for wall in walls:
        assert renovated[wall.identifier].component_ids[1:] == wall.component_ids
    drivers = dict(stage.quantities[0].drivers)
    assert drivers["element_area_m2"] == pytest.approx(sum(e.area_m2 for e in walls))


def test_basement_floor_targets_only_the_ground_slab(library, renovations):
    base = building(library)
    child = apply_candidates(base, renovations.get("insulate_basement.floor_eps_45_screed_50"))
    floors = [e for e in base.elements if e.role == Role.GROUND_FLOOR]
    # Over a heated basement the ground-level floor is an intermediate floor.
    assert {e.boundary for e in floors} == {"Ground"}
    assert next(e for e in base.elements
                if e.identifier.endswith(".ground_floor")).role == Role.INTERMEDIATE_FLOOR
    assert child.stages[0].quantities[0].measure_type == "insulate_basement"
    assert dict(child.stages[0].quantities[0].drivers)["element_area_m2"] == pytest.approx(360)
    assert {q.element_id for q in child.stages[0].material_flows.installed} == {
        e.identifier for e in floors if e.boundary == "Ground"}


def test_window_replacement_removes_units_but_upgrade_retains_them(library, renovations):
    base = building(library)
    replaced = apply_candidates(base, renovations.get("replace_window.u_0_90")).stages[0]
    upgraded = apply_candidates(
        base, renovations.get("upgrade_window.insulating_glass_inner_sash"))
    windows = [e for e in base.elements if e.role == Role.WINDOW]
    area = sum(e.area_m2 for e in windows)
    assert len(replaced.material_flows.removed) == len(windows)
    flows = upgraded.stages[0].material_flows
    assert not flows.removed
    assert [q.kind for q in flows.installed] == ["installation"]
    glazing = upgraded.installations[0]
    assert glazing.quantity == pytest.approx(0.75 * area)
    assert glazing.mass_kg == pytest.approx(20 * 0.75 * area)
    assert {e.construction.u_value for e in upgraded.elements if e.role == Role.WINDOW} == {1.3}
    assert dict(upgraded.stages[0].quantities[0].drivers)["window_count"] == pytest.approx(area / 1.08)


def test_ventilation_quantities_follow_geometry_and_existing_system(library, renovations):
    candidate = renovations.get("upgrade_ventilation.ftx_080")
    layout = candidate.payload.layout
    base = building(library)
    drivers = ventilation_drivers(base, layout, "S")
    floor = 30 * 12 * 5  # four storeys over a conditioned basement
    assert drivers["floor_area_m2"] == pytest.approx(floor)
    assert drivers["airflow_l_s"] == pytest.approx(0.35 * floor)
    assert drivers["ahu_count"] == math.ceil(0.35 * floor / 300)
    risers = math.ceil(360 / 120)
    network = risers * (4 * 2.8 + 2.4) + 5 * 360 * 0.08  # risers reach the basement
    terminals = math.ceil(floor / 15) + math.ceil(floor / 25)
    assert drivers["duct_length_m"] == pytest.approx(2 * network + terminals * 4.0)
    exhaust_only = ventilation_drivers(base, layout, "F")
    assert exhaust_only["exhaust_terminal_count"] == 0
    assert exhaust_only["duct_length_m"] == pytest.approx(network + math.ceil(floor / 15) * 4.0)
    assert ventilation_drivers(base, layout, "FTX")["duct_length_m"] == 0

    child = apply_candidates(base, candidate)
    assert child.hvac.airflow.topology == "FTX"
    assert child.hvac.airflow.sensible_recovery_effectiveness == 0.8
    assert child.hvac.airflow.mechanical_vent_l_s_m2 == 0.35
    duct = next(i for i in child.installations if i.product_id.startswith("duct"))
    assert duct.quantity == pytest.approx(drivers["duct_length_m"])
    assert duct.mass_kg == pytest.approx(2.6 * duct.quantity)


def test_installations_and_quantities_survive_snapshots_and_lineage(library, renovations):
    base = building(library)
    child = apply_candidates(base, renovations.get("upgrade_ventilation.ftx_080"),
                             renovations.get("insulate_roof.roof_stone_wool_board_150"))
    snapshot = child.snapshot()
    assert snapshot.to_dict()["schema"] == "epsm.building/9"
    assert base.snapshot().to_dict()["schema"] == "epsm.building/8"
    restored = Building.from_snapshot(BuildingSnapshot.from_dict(snapshot.to_dict()))
    assert restored.installations == child.installations
    restored.restore_lineage(child.lineage_to_dict())
    assert restored.stages[0].quantities == child.stages[0].quantities
    assert len(restored.stages[0].material_flows.installed) == len(
        child.stages[0].material_flows.installed)


def test_one_stage_cannot_renovate_an_element_twice(library, renovations):
    base = building(library)
    with pytest.raises(ValueError, match="already in this stage"):
        apply_candidates(base, renovations.get("replace_window.u_0_90"),
                         renovations.get("upgrade_window.insulating_glass_inner_sash"))
    from dataclasses import replace

    ftx = renovations.get("upgrade_ventilation.ftx_080")
    only_f = replace(ftx, payload=replace(ftx.payload, from_ventilation=("F",)))
    with pytest.raises(ValueError, match="cannot replace S"):
        resolve_candidate(base, only_f)


def test_hosts_bring_scaled_sealing_and_sealing_never_stands_alone(library, renovations, caplog):
    base = building(library)
    windows = renovations.get("replace_window.u_0_90")
    walls = renovations.get("insulate_wall.stone_wool_200")
    sealing = renovations.get("seal_envelope.renovated_joints")
    outdoor = {e.identifier: e.area_m2 for e in base.elements if e.boundary == "Outdoors"}
    before = base.hvac.airflow.envelope_infiltration_ach

    with caplog.at_level("WARNING", logger="epsm_core.measures"):
        child = apply_candidates(base, windows, walls)
    stage = child.stages[0]
    assert stage.measure_ids == (windows.candidate_id, walls.candidate_id, sealing.candidate_id)
    renovated = sum(a for i, a in outdoor.items()
                    if i in {e.identifier for e in base.elements
                             if e.role in {Role.WINDOW, Role.EXT_WALL}})
    share = renovated / sum(outdoor.values())
    effects = dict(stage.quantities[-1].effects)
    assert effects["envelope_share"] == pytest.approx(share)
    assert child.hvac.airflow.envelope_infiltration_ach == pytest.approx(
        before * (1 - sealing.payload.nominal_reduction * share))
    assert any(getattr(r, "epsm_event", "") == "renovation.sealing.default_applied"
               for r in caplog.records)
    assert len(stage.material_flows.installed) == len(
        apply_candidates(base, windows, walls, companions=False).stages[0].material_flows.installed)

    assert apply_candidates(base, windows, companions=False).hvac.airflow.envelope_infiltration_ach == before
    with pytest.raises(ValueError, match="cannot be applied by itself"):
        apply_candidates(base, sealing)
    with pytest.raises(ValueError, match="cannot be applied by itself"):
        resolve_candidate(base, sealing)
    with pytest.raises(ValueError, match="cannot be applied by itself"):
        apply_candidates(base, renovations.get("insulate_roof.roof_stone_wool_board_150"), sealing)


def test_attic_basement_ceiling_and_interior_targets(library, renovations):
    from epsm_core.specs.geometry import RoofSpec

    unheated = Building(
        preset="illustrative-reference",
        construction_set=library.get("mf_se02", state="existing").construction_set,
        geometry=GeometrySpec.from_footprint(Footprint.rectangle(30, 12), storeys=4,
                                             storey_height_m=2.8, basement_depth_m=2.4,
                                             basement_conditioned=False))
    ceiling = apply_candidates(unheated, renovations.get("insulate_basement.ceiling_stone_wool_100"))
    assert {q.element_id for q in ceiling.stages[0].material_flows.installed} == {"main.ground_floor"}
    with pytest.raises(ValueError, match="unheated basement"):
        apply_candidates(building(library), renovations.get("insulate_basement.ceiling_stone_wool_100"))
    interior = apply_candidates(unheated, renovations.get("insulate_wall.interior_wood_fibre_70"))
    wall = next(e for e in interior.elements if e.role == Role.EXT_WALL and e.boundary == "Outdoors")
    assert wall.construction.components[-1].name.startswith("Interior wood-fibre")
    attic = Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
        Footprint.rectangle(30, 12), storeys=4, storey_height_m=2.8,
        roof=RoofSpec(shape="gable", pitch_deg=27, topology="cold_attic")))
    top = next(e for e in attic.elements if e.role == Role.TOP_FLOOR)
    measure = resolve_candidate(attic, renovations.get("insulate_roof.attic_cellulose_300"))
    assert top.boundary == "Internal" and measure.target_element_ids == (top.identifier,)


def test_pv_is_sized_from_the_roof_and_dhw_use_is_reduced(library, renovations):
    from epsm_core.measures import pv_drivers
    from epsm_core.specs.geometry import RoofSpec

    pv = renovations.get("install_pv.roof_south_15")
    flat = building(library)
    drivers = pv_drivers(flat, pv.payload)
    assert drivers["pv_area_m2"] == pytest.approx(0.8 * 360)
    assert drivers["pv_capacity_kwp"] == pytest.approx(0.8 * 360 * 0.13)
    child = apply_candidates(flat, pv)
    array = child.hvac.renewables.pv_systems[-1]
    assert (array.tilt_deg, array.azimuth_deg, array.system_losses_pct) == (15, 180, 12)
    assert array.dc_capacity_kw == pytest.approx(drivers["pv_capacity_kwp"])
    module = next(i for i in child.installations if i.product_id == "pv.module_mono_si")
    assert module.quantity == pytest.approx(drivers["pv_capacity_kwp"] * 4.785)
    gable = Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
        Footprint.rectangle(30, 12), storeys=4, storey_height_m=2.8,
        roof=RoofSpec(shape="gable", pitch_deg=27, topology="cold_attic")))
    roof = sum(e.area_m2 for e in gable.elements if e.role == Role.ROOF)
    assert pv_drivers(gable, pv.payload)["pv_area_m2"] == pytest.approx(0.3 * roof)

    dhw = renovations.get("reduce_dhw.low_flow_fittings")
    reduced = apply_candidates(flat, dhw)
    assert reduced.operation.dhw_kwh_m2_year == pytest.approx(
        flat.operation.dhw_kwh_m2_year * (1 - dhw.payload.fraction))
    fittings = reduced.installations[0]
    assert fittings.quantity == pytest.approx(flat.effective_load_reference_area_m2)
    refs = dict(fittings.factor_refs)
    assert refs["carbon_reference_id"] == "epsm-derived:dhw.low_flow_fitting_set"
    # The installation carries the catalogue's own reference. Since Data 0.10 its
    # A1-A3 is resolved per machine from EPD data, and is None until then.
    (product,) = dhw.products
    assert json.loads(refs["carbon_reference"])["modules"]["A1A3"] == (
        product.carbon_reference.modules["A1A3"])


def test_every_payload_type_has_a_resolver_and_every_operation_an_applier(library, renovations):
    from epsm_data.renovation import PAYLOADS

    from epsm_core.measures import RESOLVERS
    from epsm_core.renovation_apply import APPLIERS, ResolvedMeasure

    assert set(RESOLVERS) == set(PAYLOADS.values())
    with pytest.raises(TypeError, match="Cannot renovate"):
        building(library).renovate(object())
    with pytest.raises(TypeError, match="No applier"):
        ResolvedMeasure("x", (object(),))
    assert len(APPLIERS) == 5


def test_each_installed_occurrence_records_its_measure(library, renovations):
    base = building(library, ventilation="F")
    child = apply_candidates(base, renovations.get("insulate_wall.stone_wool_200"),
                             renovations.get("replace_window.u_0_90"),
                             renovations.get("upgrade_ventilation.ftx_080"))
    stage = child.stages[0]
    by = dict(stage.installed_by)
    assert set(by) == {q.occurrence_id for q in stage.material_flows.installed}
    roles = {q.role for q in stage.material_flows.installed
             if by[q.occurrence_id] == "insulate_wall.stone_wool_200"}
    assert roles == {Role.EXT_WALL.value}
    windows = {by[q.occurrence_id] for q in stage.material_flows.installed if q.kind == "window"}
    assert windows == {"replace_window.u_0_90"}
    assert any(by[q.occurrence_id] == "upgrade_ventilation.ftx_080"
               for q in stage.material_flows.installed)
    assert stage.installing_measure("missing") is None
    restored = BuildingSnapshot.from_dict(child.snapshot().to_dict()).to_building()
    restored.restore_lineage(json.loads(json.dumps(child.lineage_to_dict())))
    assert restored.stages[0].installed_by == stage.installed_by
    broken = child.lineage_to_dict()
    broken["stages"][0]["installed_by"] = {"unknown": "insulate_wall.stone_wool_200"}
    with pytest.raises(ValueError, match="Installing measures"):
        BuildingSnapshot.from_dict(child.snapshot().to_dict()).to_building().restore_lineage(broken)


def test_candidates_apply_as_a_dated_stage(library, renovations):
    child = apply_candidates(building(library), renovations.get("replace_window.u_0_90"),
                             year=2030)
    assert child.stages[0].year == 2030
    assert child.material_flows[0].year == 2030


def test_a_ventilation_measure_sets_fan_power_where_a_heating_delivery_exists(library):
    from epsm_data.profiles import HVACTemplate
    from epsm_data.renovation import SystemOperation

    template = HVACTemplate("test.ftx", {
        "airflow": {"topology": "FTX", "mechanical_vent_l_s_m2": 0.35,
                    "natural_exchange_ach": 0.0, "sensible_recovery_effectiveness": 0.8},
        "delivery": {"heating": {"specific_fan_power_w_per_l_s": 0.9}}}, ("test",), ())
    operation = SystemOperation("replace_hvac", template)
    base = building(library)
    heating = base.hvac.delivery.heating
    child = base.renovate(operation)
    assert child.hvac.delivery.heating.specific_fan_power_w_per_l_s == 0.9
    assert child.hvac.delivery.heating.carrier == heating.carrier
    assert child.hvac.delivery.heating.source == heating.source

    loads_only = building(library)
    loads_only.hvac = loads_only.hvac.with_changes(
        delivery=loads_only.hvac.delivery.model_copy(update={"heating": None}))
    child = loads_only.renovate(operation)
    assert child.hvac.airflow.topology == "FTX"
    assert child.hvac.delivery.heating is None


def test_roof_boards_insulate_a_compact_roof(library, renovations):
    base = Building(
        preset="illustrative-reference",
        construction_set=library.get("mf_se03", state="existing").construction_set)
    top = [e for e in base.elements if e.role == Role.TOP_FLOOR]
    assert base.geometry.roof.topology == "compact"
    assert not [e for e in base.elements if e.role == Role.ROOF]
    child = apply_candidates(base, renovations.get("insulate_roof.roof_stone_wool_board_150"))
    renovated = {e.identifier: e for e in child.elements}
    for element in top:
        before, after = element.construction, renovated[element.identifier].construction
        assert after.application == Role.TOP_FLOOR
        assert len(after.components) == len(before.components) + 1
        assert after.u_value < before.u_value
    assert {q.element_id for q in child.stages[0].material_flows.installed} == {
        e.identifier for e in top}


def test_roof_boards_leave_cold_attics_alone(library, renovations):
    attic = Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
        Footprint.rectangle(30, 12), storeys=4, storey_height_m=2.8,
        roof=RoofSpec(shape="gable", pitch_deg=27, topology="cold_attic")))
    with pytest.raises(ValueError, match="compact"):
        apply_candidates(attic, renovations.get("insulate_roof.roof_stone_wool_board_150"))


def reference_buildings(library):
    """Buildings that together offer every envelope role and system a candidate targets."""
    existing = library.get("mf_se02", state="existing").construction_set

    def make(roof, **geometry):
        return Building(preset="illustrative-reference", construction_set=existing,
                        geometry=GeometrySpec.from_footprint(
                            Footprint.rectangle(20, 10), storeys=2, storey_height_m=2.8,
                            roof=roof, **geometry))

    return {
        "compact roof, unheated basement": make(RoofSpec(), basement_depth_m=2.4,
                                                basement_conditioned=False),
        "cold attic": Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
            Footprint.rectangle(30, 12), storeys=4, storey_height_m=2.8,
            roof=RoofSpec(shape="gable", pitch_deg=27, topology="cold_attic"))),
        "heated basement": make(RoofSpec(), basement_depth_m=2.4, basement_conditioned=True),
        "natural ventilation": building(library, ventilation="S"),
    }


def test_every_standalone_candidate_changes_a_reference_building(
        library, renovations, synthetic_weather):
    weather = Weather.from_epw(synthetic_weather)
    buildings = reference_buildings(library)
    baseline = {name: b.to_spec(weather).physical_hash() for name, b in buildings.items()}
    ineffective = []
    for candidate in (c for c in renovations if c.kind.standalone):
        changed = []
        for name, base in buildings.items():
            try:
                child = apply_candidates(base, candidate, design_outdoor_temperature_c=-16.0)
            except ValueError:
                continue
            if child.to_spec(weather).physical_hash() != baseline[name]:
                changed.append(name)
        if not changed:
            ineffective.append(candidate.candidate_id)
    assert not ineffective, f"Candidates that change no reference building: {ineffective}"


def _with_airflow(base, topology, flow):
    """The building with a system at this normal-use flow, open on weekdays from 7 to 18."""
    from epsm_core.specs import ScheduleSpec

    timetable = ScheduleSpec(values=tuple(1.0 if 7 <= h < 18 else 0.0 for h in range(24)))
    natural = topology == "S"
    ach = flow * base.effective_load_reference_area_m2 * 3.6 / base.geometry.conditioned_volume_m3
    base.hvac = base.hvac.with_changes(airflow=base.hvac.airflow.model_dump() | {
        "topology": topology, "sensible_recovery_effectiveness": 0.6 if topology == "FTX" else 0.0,
        "mechanical_vent_l_s_m2": 0.0 if natural else flow,
        "natural_exchange_ach": ach if natural else 0.0,
        "natural_exchange_fraction" if natural else "mechanical_vent_fraction": timetable})
    return base, timetable


@pytest.mark.parametrize("measure", ["ftx_080", "ftx_075"])
@pytest.mark.parametrize("topology", ["S", "F", "FTX"])
@pytest.mark.parametrize("use, flow, expected", [
    ("school", 3.0, 3.0), ("preschool", 2.5, 2.5), ("office", 1.3, 1.3),
    ("home", 0.35, 0.35), ("home below the minimum", 0.25, 0.35)])
def test_a_ventilation_measure_keeps_the_buildings_own_airflow(
        library, renovations, measure, topology, use, flow, expected):
    base, timetable = _with_airflow(building(library), topology, flow)
    before = base.hvac.airflow
    candidate = renovations.get(f"upgrade_ventilation.{measure}")
    child = apply_candidates(base, candidate)
    after = child.hvac.airflow
    assert after.topology == "FTX"
    assert after.mechanical_vent_l_s_m2 == pytest.approx(expected, abs=1e-6)
    assert after.envelope_infiltration_ach == before.envelope_infiltration_ach
    if topology != "S" or expected > 0.35:
        assert after.mechanical_vent_fraction == timetable
    drivers = dict(child.stages[0].quantities[0].drivers)
    airflow = expected * base.effective_load_reference_area_m2
    assert drivers["airflow_l_s"] == pytest.approx(airflow, rel=1e-5)
    assert drivers["ahu_count"] == math.ceil(round(airflow, 2) / 300)


def test_an_exhaust_measure_keeps_a_schools_airflow(library, renovations):
    base, timetable = _with_airflow(building(library), "S", 3.0)
    after = apply_candidates(base, renovations.get("upgrade_ventilation.f")).hvac.airflow
    assert after.topology == "F" and after.natural_exchange_ach == 0
    assert after.mechanical_vent_l_s_m2 == pytest.approx(3.0, abs=1e-6)
    assert after.mechanical_vent_fraction == timetable
