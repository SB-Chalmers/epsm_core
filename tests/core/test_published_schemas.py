"""Saved buildings and results match the JSON Schemas Core publishes."""

import json

import numpy as np
import pytest
from epsm_data import Catalogue, RenovationCatalogue
from jsonschema import ValidationError

from epsm_core import Building, Footprint, SimulationResult
from epsm_core.specs import GeometrySpec
from epsm_core.parity import parity_buildings
from epsm_core.schemas import (
    building_schema,
    simulation_result_schema,
    validate,
    write_schemas,
)


def _json(data):
    return json.loads(json.dumps(data, allow_nan=False))


@pytest.mark.parametrize("case", list(parity_buildings()))
def test_saved_buildings_match_the_building_schema(case):
    validate(_json(parity_buildings()[case].snapshot().to_dict()), building_schema())


def test_empty_dated_and_renovated_buildings_match_the_building_schema():
    library = Catalogue.load()
    renovations = RenovationCatalogue.load(library)
    from epsm_core.measures import apply_candidates

    base = Building(preset="illustrative-reference", construction_year=1965,
                    construction_set=library.get("mf_se02", state="existing").construction_set,
                    geometry=GeometrySpec.from_footprint(Footprint.rectangle(30, 12), storeys=4,
                                                         storey_height_m=2.8))
    child = apply_candidates(base, renovations.get("upgrade_ventilation.ftx_080"), year=2030)
    assert child.installations
    for building in (Building.empty(), base, child):
        validate(_json(building.snapshot().to_dict()), building_schema())
    for stage in child.lineage_to_dict()["stages"]:
        validate(_json(stage["after"]), building_schema())


def test_building_schema_rejects_unknown_fields_and_schemas():
    data = _json(Building(preset="illustrative-reference").snapshot().to_dict())
    with pytest.raises(ValidationError):
        validate({**data, "unexpected": 1}, building_schema())
    with pytest.raises(ValidationError):
        validate({**data, "schema": "epsm.building/99"}, building_schema())


def _result():
    axis = np.arange("2023-01-01T00", "2023-01-01T03", dtype="datetime64[h]")
    return SimulationResult(
        "run-1", {"space_heating_demand_kwh": np.float64(12.5), "missing": float("nan")},
        {"space_heating_demand_kwh": np.array([1.0, np.nan, 2.0])},
        {"space_heating_demand_kwh": "kWh"},
        {"engine": "test", "counts": (np.int64(1), 2), "nested": {"flag": np.bool_(True)}},
        {"hourly": "/tmp/hourly.npz"}, axis)


def test_results_round_trip_through_json_and_match_the_schema():
    result = _result()
    data = _json(result.to_dict())
    validate(data, simulation_result_schema())
    assert data["hourly"]["space_heating_demand_kwh"] == [1.0, None, 2.0]
    assert data["time_axis"][0] == "2023-01-01T00"
    restored = SimulationResult.from_dict(data)
    np.testing.assert_array_equal(restored.hourly["space_heating_demand_kwh"],
                                  result.hourly["space_heating_demand_kwh"])
    np.testing.assert_array_equal(restored.time_axis, result.time_axis)
    assert restored.diagnostics == {"engine": "test", "counts": [1, 2],
                                    "nested": {"flag": True}}
    with pytest.raises(ValueError, match="epsm.simulation_result/1"):
        SimulationResult.from_dict({**data, "schema": "other"})


@pytest.mark.energyplus
def test_energyplus_results_match_the_schema(energyplus, synthetic_weather, tmp_path):
    from epsm_core import Weather, engine

    building = Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
        Footprint.rectangle(8, 6), storeys=1, storey_height_m=3))
    result = engine("energyplus", energyplus=energyplus).run(
        building, weather=Weather.from_epw(synthetic_weather), directory=tmp_path / "run")
    validate(_json(result.to_dict()), simulation_result_schema())


def test_rc_results_match_the_schema():
    pytest.importorskip("epsm_rc")
    from importlib.resources import files

    from epsm_core import Weather, engine

    try:
        rc = engine("rc")
    except ValueError:
        pytest.skip("epsm_rc is not registered as an engine")
    weather = Weather.from_epw(files("epsm_rc").joinpath("data/epw/goteborg.epw"))
    result = rc.run(Building(preset="illustrative-reference"), weather=weather)
    validate(_json(result.to_dict()), simulation_result_schema())


def test_written_schemas_are_valid_draft_2020_12(tmp_path):
    from jsonschema import Draft202012Validator

    paths = write_schemas(tmp_path)
    assert sorted(p.name for p in paths) == [
        "building-spec.schema.json", "building.schema.json", "scene.schema.json",
        "simulation-result.schema.json"]
    for path in paths:
        Draft202012Validator.check_schema(json.loads(path.read_text()))
