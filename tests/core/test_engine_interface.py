"""One engine interface: a Core Building in, a SimulationResult out."""

from types import SimpleNamespace

import pytest

from epsm_core import Building, Engine, Footprint, SimulationResult, Weather, available_engines, engine, engines
from epsm_core.engines import EnergyPlusEngine
from epsm_core.specs import GeometrySpec


class _Toy:
    name = "toy"
    assumptions = ("Toy engine",)

    def __init__(self, **options):
        self.options = options

    def check(self, building, *, weather=None):
        return building.readiness()

    def run(self, building, *, weather, directory=None):
        raise NotImplementedError


def _register(monkeypatch, **factories):
    entries = {name: SimpleNamespace(name=name, value=f"tests:{name}", load=lambda f=f: f)
               for name, f in factories.items()}
    monkeypatch.setattr(engines, "_registered", lambda: entries)


def test_energyplus_is_built_in_and_satisfies_the_interface():
    created = engine("energyplus", energyplus="/opt/energyplus")
    assert isinstance(created, EnergyPlusEngine)
    assert isinstance(created, Engine)
    assert created.energyplus == "/opt/energyplus"
    assert created.assumptions
    assert "energyplus" in available_engines()


def test_check_matches_building_readiness_for_buildings_and_snapshots():
    building = Building(preset="illustrative-reference")
    energyplus = engine("energyplus")
    assert energyplus.check(building) == building.readiness(engine="energyplus")
    assert energyplus.check(building.snapshot()) == building.readiness(engine="energyplus")
    assert not energyplus.check(Building.empty())


def test_registered_engines_load_by_name_and_rc_alias(monkeypatch):
    _register(monkeypatch, toy=_Toy, epsm_rc=_Toy)
    assert available_engines() == ("energyplus", "epsm_rc", "toy")
    assert engine("toy", setting=1).options == {"setting": 1}
    assert isinstance(engine("rc"), _Toy)
    assert isinstance(engine("epsm_rc"), _Toy)


def test_unknown_engine_names_what_is_installed(monkeypatch):
    _register(monkeypatch)
    with pytest.raises(ValueError, match="Install epsm_rc.*Choose one of: 'energyplus'"):
        engine("rc")
    with pytest.raises(ValueError, match='engine="energyplus"'):
        engine("rc")
    with pytest.raises(ValueError, match="No simulation engine named 'nope'"):
        engine("nope")


def test_factory_must_return_an_engine(monkeypatch):
    _register(monkeypatch, broken=lambda: object())
    with pytest.raises(TypeError, match="name, check\\(\\) and run\\(\\)"):
        engine("broken")


def test_run_refuses_a_building_that_check_rejects(synthetic_weather, tmp_path):
    with pytest.raises(ValueError, match="not ready"):
        engine("energyplus").run(Building.empty(), weather=synthetic_weather,
                                 directory=tmp_path)


@pytest.mark.energyplus
def test_energyplus_engine_runs_a_building(energyplus, synthetic_weather, tmp_path):
    building = Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
        Footprint.rectangle(8, 6), storeys=1, storey_height_m=3))
    result = engine("energyplus", energyplus=energyplus).run(
        building, weather=Weather.from_epw(synthetic_weather), directory=tmp_path / "run")
    assert isinstance(result, SimulationResult)
    assert result.diagnostics["building_snapshot_id"] == building.snapshot().sha256
    assert result.scalars


def test_building_readiness_takes_no_weather():
    from epsm_core import Building

    with pytest.raises(TypeError, match="weather"):
        Building.empty().readiness(weather=None)
