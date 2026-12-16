"""Researcher verbs and the shared results shape (handbook engineering style)."""

import json

import numpy as np
import pytest

from epsm_core import Building, Readiness, SimulationResult


def _result():
    axis = np.arange("2023-01-01T00", "2023-03-01T00", dtype="datetime64[h]")
    heating = np.ones(axis.size)
    heating[5] = np.nan
    return SimulationResult("run-1", {"space_heating_demand_kwh": float(np.nansum(heating))},
                            {"space_heating_demand_kwh": heating}, {"space_heating_demand_kwh": "kWh"},
                            {}, {}, axis)


def test_building_check_uses_the_shared_verb():
    building = Building(preset="illustrative-reference")
    assert building.check() == building.readiness()
    assert building.check("energyplus") == building.readiness(engine="energyplus")
    assert Building.empty().check().missing[0] == "geometry"


def test_building_run_refuses_unready_buildings(synthetic_weather, tmp_path):
    with pytest.raises(ValueError, match="not ready"):
        Building.empty().run(
            weather=synthetic_weather, engine="energyplus", directory=tmp_path
        )


def test_building_run_defaults_to_rc(monkeypatch, synthetic_weather, tmp_path):
    from epsm_core import engines

    chosen = []

    def create(name, **options):
        chosen.append(name)
        return engines.EnergyPlusEngine(**options)

    monkeypatch.setattr(engines, "engine", create)
    with pytest.raises(ValueError, match="not ready"):
        Building.empty().run(weather=synthetic_weather, directory=tmp_path)
    assert chosen == ["rc"]


def test_representations_suggest_the_next_step():
    assert repr(Building.empty()).endswith("; try building.check()")
    assert repr(Readiness()).endswith("next: run(weather=...)")
    assert repr(Readiness(missing=("geometry",))).endswith("first to fix: geometry")
    text = repr(_result())
    assert text.endswith("; try result.table()") and "space_heating_kwh=1415" in text
    assert len(text) < 200


def test_results_shape_table_dataframe_and_export(tmp_path):
    pytest.importorskip("pandas")
    result = _result()
    table = result.table()
    assert list(table.columns) == ["run_id", "space_heating_demand_kwh"]
    assert table.iloc[0]["space_heating_demand_kwh"] == 1415.0
    frame = result.to_dataframe()
    assert len(frame) == 1416 and frame.index.name == "time"
    assert np.isnan(frame["space_heating_demand_kwh"].iloc[5])
    saved = json.loads(result.export(tmp_path / "result.json").read_text())
    assert SimulationResult.from_dict(saved).run_id == "run-1"
    assert result.export(tmp_path / "hourly.csv").read_text().startswith("time,")
    with pytest.raises(ValueError, match=".json, .csv or .xlsx"):
        result.export(tmp_path / "result.txt")


@pytest.mark.parametrize("kind", ["monthly", "hourly"])
def test_plot_returns_a_figure_without_showing_it(kind):
    pytest.importorskip("matplotlib")
    import matplotlib

    matplotlib.use("Agg")
    figure = _result().plot(kind)
    assert figure.axes[0].get_ylabel() == "space_heating_demand_kwh [kWh]"
    if kind == "monthly":
        heights = [bar.get_height() for bar in figure.axes[0].patches]
        assert heights == [743.0, 672.0]
    with pytest.raises(ValueError, match="No hourly signal"):
        _result().plot(kind, signal="nope")
    with pytest.raises(ValueError, match="Unknown plot kind"):
        _result().plot("pie")
