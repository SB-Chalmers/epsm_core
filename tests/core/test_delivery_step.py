"""The shared delivery step reproduces the separate FVP, heating and PV accounting."""

from types import SimpleNamespace

import numpy as np
import pytest

import epsm_core.pv
from epsm_core import apply_delivery
from epsm_core.specs import DeliverySpec, FVPSpec, HeatingDeliverySpec, PVSpec, ScheduleSpec
from epsm_core.delivery import fvp_delivery
from epsm_core.heating_delivery import heating_delivery


def _fvp(building):
    return building.updated(
        airflow=building.airflow.updated(topology="F", sensible_recovery_effectiveness=0),
        delivery=DeliverySpec(fvp=FVPSpec(cop=3, capacity_kw=4)),
    )


def _heating(building):
    return building.updated(
        load_reference_area_m2=1000,
        delivery=DeliverySpec(
            heating=HeatingDeliverySpec(
                carrier="district_heat",
                efficiency=0.9,
                net_distribution_loss_kwh_m2_year=5,
                specific_fan_power_w_per_l_s=2,
                source="synthetic shared-step check",
            ),
        ),
    )


def test_no_delivery_returns_nothing(building):
    hours = building.climate.hours_in_year
    assert apply_delivery(building, space_heating_kwh=np.ones(hours)) == {}


@pytest.mark.parametrize("delivery", [_fvp, _heating])
def test_shared_step_matches_separate_functions(building, delivery):
    spec = delivery(building)
    hours = spec.climate.hours_in_year
    rng = np.random.default_rng(0)
    heating, dhw = rng.uniform(0, 8, hours), rng.uniform(0, 2, hours)
    indoor = rng.uniform(18, 23, hours)
    airflow = spec.airflow.updated(
        mechanical_vent_l_s_m2=0.35,
        mechanical_vent_fraction=ScheduleSpec(values=(1,) * 12 + (0.5,) * 12),
    )
    report = SimpleNamespace(
        data={
            "load_reference_area_m2": 1000,
            "zones": {
                name: {
                    "conditioned": True,
                    "load_reference_area_m2": area,
                    "airflow_input": airflow.model_dump(mode="json"),
                }
                for name, area in (("a", 600.0), ("b", 400.0))
            },
        }
    )
    expected = {
        **fvp_delivery(spec, heating, dhw, indoor),
        **heating_delivery(spec, heating, report),
    }
    if spec.delivery.heating and not spec.delivery.fvp:
        # The heating system also heats the hot water: demand / efficiency, no loss.
        expected["dhw_carrier_input_kwh"] = dhw / spec.delivery.heating.efficiency
    result = apply_delivery(
        spec,
        space_heating_kwh=heating,
        dhw_kwh=dhw,
        exhaust_temperature_c=indoor,
        reference_area_m2=1000,
        airflows=[(600.0, airflow), (400.0, airflow)],
    )
    assert result.keys() == expected.keys()
    for key, values in expected.items():
        np.testing.assert_array_equal(result[key], values)


def test_fvp_requires_dhw_and_exhaust_temperature(building):
    spec = _fvp(building)
    with pytest.raises(ValueError, match="FVP"):
        apply_delivery(spec, space_heating_kwh=np.ones(spec.climate.hours_in_year))


def test_heating_area_defaults_to_load_reference_area(building):
    spec = building.updated(
        load_reference_area_m2=800,
        delivery=DeliverySpec(
            heating=HeatingDeliverySpec(
                carrier="district_heat", net_distribution_loss_kwh_m2_year=5, source="test"
            )
        ),
    )
    result = apply_delivery(spec, space_heating_kwh=np.zeros(spec.climate.hours_in_year))
    assert result["net_distribution_loss_kwh"].sum() == pytest.approx(4000)


def test_pv_generation_sums_every_system(building, monkeypatch):
    hours = building.climate.hours_in_year
    calls = []

    def fake_pvwatts(pv, climate):
        calls.append(pv.dc_capacity_kw)
        return {"pv_hourly_kwh": np.full(hours, pv.dc_capacity_kw / 10)}

    monkeypatch.setattr(epsm_core.pv, "run_pvwatts", fake_pvwatts)
    spec = building.updated(
        renewables={"pv_systems": [PVSpec(dc_capacity_kw=5), PVSpec(dc_capacity_kw=10)]}
    )
    result = apply_delivery(spec, space_heating_kwh=np.zeros(hours))
    assert calls == [5, 10]
    assert result.keys() == {"pv_generation_kwh"}
    np.testing.assert_allclose(result["pv_generation_kwh"], 1.5)
