"""Output discovery follows owner contracts without starting EnergyPlus."""

import pytest

from epsm_core import Building, Weather


def test_public_output_catalogue_has_normalized_and_explicit_zone_signals(
    monkeypatch, synthetic_weather
):
    import epsm_core
    from epsm_core.outputs import output_capabilities
    from epsm_core.specs import DeliverySpec

    def forbidden(*args, **kwargs):
        raise AssertionError("Output discovery initialized EnergyPlus")

    monkeypatch.setattr(epsm_core.compiler.EnergyPlusCompiler, "__init__", forbidden)
    building = Building(preset="illustrative-reference")
    building.hvac = building.hvac.with_changes(delivery=DeliverySpec())
    weather = Weather.from_epw(synthetic_weather)
    catalogue = output_capabilities(building, weather=weather)
    outputs = {(row["name"], row["resolution"], row["level"]): row for row in catalogue["outputs"]}
    assert outputs["space_heating_demand_kwh", "hourly", "building"]["unit"] == "kWh"
    assert outputs["space_heating_demand_kwh", "annual", "building"]["available"]
    assert not outputs["space_heating_carrier_input_kwh", "annual", "building"]["available"]
    zones = building.resolve(weather).zones
    assert all(
        (f"Zone Mean Air Temperature::{name.upper()}", "hourly", "zone") in outputs
        for name in zones
    )


def test_arbitrary_compiler_request_is_recorded_as_unverified():
    from epsm_core.outputs import output_capabilities
    from epsm_core.settings import CompilerSettings, HourlyOutputRequest

    settings = CompilerSettings(hourly_outputs=(HourlyOutputRequest(name="Imaginary Energy"),))
    catalogue = output_capabilities(settings=settings)
    assert catalogue["unverified_requests"][0]["name"] == "IMAGINARY ENERGY"
    assert all(row["name"] != "Imaginary Energy" for row in catalogue["outputs"])


@pytest.mark.energyplus
def test_guaranteed_normalized_descriptors_match_actual_engine_results(
    building, energyplus, tmp_path
):
    from epsm_core.outputs import output_capabilities
    from epsm_core.runner import EnergyPlusRunner

    result = EnergyPlusRunner(energyplus).run(building, tmp_path / "engine")
    for descriptor in output_capabilities()["outputs"]:
        if not descriptor["available"]:
            continue
        collection = result.hourly if descriptor["resolution"] == "hourly" else result.scalars
        assert descriptor["name"] in collection
        assert result.units[descriptor["name"]] == descriptor["unit"]


def test_every_output_has_a_plain_label_and_one_sentence_description(synthetic_weather):
    from epsm_core.outputs import output_capabilities

    building = Building(preset="illustrative-reference")
    catalogue = output_capabilities(building, weather=Weather.from_epw(synthetic_weather))
    for row in catalogue["outputs"] + catalogue["derived_outputs"]:
        plain = row["label"].split(", ")[0]  # Zone rows name the zone after the label.
        assert plain and "_" not in plain, row["name"]
        assert row["description"].endswith(".") and row["description"].count(". ") == 0
    labels = {(row["name"], row["label"]) for row in catalogue["outputs"]}
    assert ("space_heating_demand_kwh", "Space heating demand") in labels


def test_delivered_energy_is_listed_as_derived_with_its_source():
    from epsm_core.outputs import output_capabilities
    from epsm_core.specs import DeliverySpec, HeatingDeliverySpec

    (row,) = output_capabilities()["derived_outputs"]
    assert row["name"] == "delivered_energy"
    assert row["source"] == "epsm_core.delivered_energy"
    assert not row["available"] and row["reason"]
    assert all(r["name"] != "delivered_energy" for r in output_capabilities()["outputs"])
    building = Building(preset="illustrative-reference")
    heating = HeatingDeliverySpec(carrier="district_heat", source="test")
    building.hvac = building.hvac.with_changes(delivery=DeliverySpec(heating=heating))
    (row,) = output_capabilities(building)["derived_outputs"]
    assert row["available"] and "reason" not in row


def test_release_file_lists_everything_with_conditions(tmp_path):
    import json

    from epsm_core import __version__
    from epsm_core.outputs import output_capabilities
    from epsm_core.cli import main

    main(["--log-level", "OFF", "output-capabilities", str(tmp_path)])
    (path,) = tmp_path.iterdir()
    assert path.name == "output-capabilities-energyplus.json"
    published = json.loads(path.read_text())
    assert published["core_version"] == __version__
    assert published["format"] == "epsm-output-capabilities/1"
    assert published["outputs"] == output_capabilities()["outputs"]
    conditional = [row for row in published["outputs"] if not row["available"]]
    assert conditional and all(row["reason"] for row in conditional)


def test_hot_water_carrier_input_needs_heating_delivery_without_fvp():
    from epsm_core.outputs import delivery_output_capabilities
    from epsm_core.specs import DeliverySpec, HeatingDeliverySpec

    def available(building):
        rows = delivery_output_capabilities(building)
        return {row["available"] for row in rows if row["name"] == "dhw_carrier_input_kwh"}

    building = Building(preset="illustrative-reference")
    building.hvac = building.hvac.with_changes(delivery=DeliverySpec())
    assert available(building) == {False}
    heating = HeatingDeliverySpec(carrier="district_heat", source="test")
    building.hvac = building.hvac.with_changes(delivery=DeliverySpec(heating=heating))
    assert available(building) == {True}
