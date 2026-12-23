"""Heat-pump measures replace the heat generator and are sized from the design heat load."""

import dataclasses

import numpy as np
import pytest
from epsm_data import Catalogue, RenovationCatalogue

candidates = pytest.importorskip("epsm_data.renovation.candidates")
if not hasattr(candidates, "HeatingSwap"):
    pytest.skip("needs epsm_data with the heat-pump measure", allow_module_level=True)

from epsm_core import Building, Weather, apply_delivery
from epsm_core.specs import DeliverySpec, FVPSpec, ScheduleSpec  # noqa: E402
from epsm_core.measures import apply_candidates  # noqa: E402
from epsm_core.takeoff import (  # noqa: E402
    AIR_HEAT_CAPACITY_J_M3K,
    GROUND_TEMPERATURE_FACTOR,
)

DVUT = -16.0


@pytest.fixture(scope="module")
def library():
    return Catalogue.load()


@pytest.fixture(scope="module")
def heat_pump(library):
    return RenovationCatalogue.load(library).get("install_heat_pump.air_water")


@pytest.fixture
def existing(library):
    return Building(
        preset="illustrative-reference",
        construction_set=library.get("mf_se03", state="existing").construction_set,
    )


def expected_load_kw(building):
    transmission = sum(
        e.construction.u_value * e.area_m2
        * (1 if e.boundary == "Outdoors" else GROUND_TEMPERATURE_FACTOR)
        for e in building.elements if e.boundary in ("Outdoors", "Ground"))
    airflow, geometry = building.hvac.airflow, building.geometry
    area = building.effective_load_reference_area_m2
    flow = (airflow.mechanical_vent_l_s_m2 * area / 1000
            * (1 - airflow.sensible_recovery_effectiveness)
            + airflow.infiltration_design_flow_m3_s(reference_area_m2=area,
                                                    volume_m3=geometry.conditioned_volume_m3)
            + airflow.natural_exchange_ach * geometry.conditioned_volume_m3 / 3600)
    return (transmission + AIR_HEAT_CAPACITY_J_M3K * flow) * (21 - DVUT) / 1000


def test_heat_pump_replaces_the_generator_and_keeps_airflow_and_pv(existing, heat_pump):
    assert existing.hvac.delivery.heating.carrier == "district_heat"
    renovated = apply_candidates(existing, heat_pump, design_outdoor_temperature_c=DVUT)
    heating = renovated.hvac.delivery.heating
    assert heating.carrier == "heat_pump"
    assert set(heating.heat_pump_cop.values) == {2.4}
    assert renovated.hvac.airflow == existing.hvac.airflow
    assert renovated.hvac.renewables == existing.hvac.renewables
    assert existing.hvac.delivery.heating.carrier == "district_heat"


def test_stage_quantities_carry_the_sized_heat_pump(existing, heat_pump):
    renovated = apply_candidates(existing, heat_pump, design_outdoor_temperature_c=DVUT)
    (quantities,) = renovated.stages[0].quantities
    drivers, effects = dict(quantities.drivers), dict(quantities.effects)
    assert drivers["heating_capacity_kw"] == pytest.approx(expected_load_kw(existing))
    assert effects["design_heat_load_kw"] == drivers["heating_capacity_kw"]
    assert effects["design_outdoor_temperature_c"] == DVUT
    (unit,) = [i for i in renovated.installations if i.product_id == "heat_pump.air_water_unit"]
    assert unit.unit == "kW"
    assert unit.quantity == pytest.approx(drivers["heating_capacity_kw"])


def test_a_colder_site_needs_a_larger_unit(existing, heat_pump):
    def capacity(dvut):
        child = apply_candidates(existing, heat_pump, design_outdoor_temperature_c=dvut)
        return dict(child.stages[0].quantities[0].drivers)["heating_capacity_kw"]

    assert capacity(-30) / capacity(-10) == pytest.approx(51 / 31)


def test_clear_errors_when_the_heat_source_cannot_be_replaced(existing, heat_pump):
    with pytest.raises(ValueError, match="design_outdoor_temperature_c"):
        apply_candidates(existing, heat_pump)
    with pytest.raises(ValueError, match="below the heating setpoint"):
        apply_candidates(existing, heat_pump, design_outdoor_temperature_c=25)
    fuel_only = dataclasses.replace(
        heat_pump, payload=dataclasses.replace(heat_pump.payload, from_heating=("fuel",)))
    with pytest.raises(ValueError, match="cannot replace district_heat heating"):
        apply_candidates(existing, fuel_only, design_outdoor_temperature_c=DVUT)
    fvp = existing.copy()
    fvp.hvac = fvp.hvac.with_changes(
        airflow=fvp.hvac.airflow.updated(topology="F", sensible_recovery_effectiveness=0),
        delivery=DeliverySpec(fvp=FVPSpec(cop=3, capacity_kw=5)))
    with pytest.raises(ValueError, match="exhaust-air heat pump"):
        apply_candidates(fvp, heat_pump, design_outdoor_temperature_c=DVUT)
    none = existing.copy()
    none.hvac = none.hvac.with_changes(delivery=DeliverySpec())
    with pytest.raises(ValueError, match="no heating delivery"):
        apply_candidates(none, heat_pump, design_outdoor_temperature_c=DVUT)


def test_both_engines_see_the_heat_pump_through_the_shared_step(
        existing, heat_pump, synthetic_weather):
    renovated = apply_candidates(existing, heat_pump, design_outdoor_temperature_c=DVUT)
    spec = renovated.to_spec(Weather.from_epw(synthetic_weather))
    demand = np.full(spec.climate.hours_in_year, 2.4)
    delivered = apply_delivery(spec, space_heating_kwh=demand)
    np.testing.assert_allclose(delivered["space_heating_carrier_input_kwh"], 1.0)


def test_material_flows_keep_the_rated_capacity_for_lca(existing, heat_pump):
    renovated = apply_candidates(existing, heat_pump, design_outdoor_temperature_c=DVUT)
    capacity = dict(renovated.stages[0].quantities[0].drivers)["heating_capacity_kw"]
    (flow,) = renovated.material_flows
    (row,) = [r for r in flow.installed if r.material_id == "heat_pump.air_water_unit"]
    assert row.capacity_kw == pytest.approx(capacity)
    assert row.count is None and row.area_m2 is None and row.length_m is None
    (data,) = [r for r in flow.to_dict()["installed"]
               if r["material_id"] == "heat_pump.air_water_unit"]
    assert data["capacity_kw"] == pytest.approx(capacity)


def test_heat_pump_size_uses_the_highest_setpoint_of_any_year(existing, heat_pump):
    hourly = [22.0 if h % 24 >= 6 else 18.0 for h in range(366 * 24)]
    existing.operation = existing.operation.updated(
        heating_setpoint=ScheduleSpec.annual(hourly, calendar_year=2024))
    renovated = apply_candidates(existing, heat_pump, design_outdoor_temperature_c=DVUT)
    (quantities,) = renovated.stages[0].quantities
    assert dict(quantities.effects)["indoor_temperature_c"] == 22
