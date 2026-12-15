"""Configurable warm-up limits and the distinct warm-up convergence failure (#90)."""

from types import SimpleNamespace

import pytest

from epsm_core.compiler import EnergyPlusCompiler
from epsm_core.settings import CompilerSettings
from epsm_core.diagnostics import category, error_diagnostics
from epsm_core.failures import (
    ENERGYPLUS_NUMERICAL_FAILURE,
    WARMUP_CONVERGENCE_FAILURE,
    engine_failure_code,
)

WARMUP_SEVERE = (
    ' ** Severe  ** CheckWarmupConvergence: Loads Initialization, Zone="STOREY_1" did not'
    " converge after 25 warmup days.\n"
    " ** ~~~ ** See Warmup Convergence Information in .eio file for details.\n"
    ' ** ~~~ ** ..Environment(RunPeriod)="ANNUAL"\n'
    " ** ~~~ ** ..Max Temp Comparison = 0.62 vs Temperature Convergence Tolerance=0.40 -- Fail"
    " Convergence\n"
)


def emitter_only(settings):
    compiler = object.__new__(EnergyPlusCompiler)
    compiler.settings = settings
    compiler.geometry_cache = None
    compiler.validator = SimpleNamespace(iter_errors=lambda _: ())
    compiler.compiler_hash = compiler.engine_hash = compiler.schema_hash = "0" * 64
    compiler.version = "test-emitter-only"
    return compiler


def test_defaults_raise_limit_and_keep_tolerances():
    settings = CompilerSettings()
    assert settings.maximum_number_of_warmup_days == 50
    assert settings.minimum_number_of_warmup_days == 1
    assert settings.loads_convergence_tolerance_value == 0.04
    assert settings.temperature_convergence_tolerance_value == 0.4


@pytest.mark.parametrize(
    "fields",
    [
        {"maximum_number_of_warmup_days": 0},
        {"minimum_number_of_warmup_days": 0},
        {"minimum_number_of_warmup_days": 30, "maximum_number_of_warmup_days": 20},
        {"loads_convergence_tolerance_value": 0},
        {"loads_convergence_tolerance_value": 0.6},
        {"temperature_convergence_tolerance_value": -0.1},
        {"temperature_convergence_tolerance_value": 0.51},
    ],
)
def test_invalid_warmup_controls_rejected(fields):
    with pytest.raises(ValueError):
        CompilerSettings(**fields)


def test_building_object_uses_settings(building):
    settings = CompilerSettings(
        maximum_number_of_warmup_days=80,
        minimum_number_of_warmup_days=6,
        loads_convergence_tolerance_value=0.02,
        temperature_convergence_tolerance_value=0.2,
    )
    compiler = emitter_only(settings)
    compiler._verified_weather = lambda _: building.climate
    model, report = compiler.compile(building)
    emitted = model["Building"]["building"]
    assert emitted["maximum_number_of_warmup_days"] == 80
    assert emitted["minimum_number_of_warmup_days"] == 6
    assert emitted["loads_convergence_tolerance_value"] == 0.02
    assert emitted["temperature_convergence_tolerance_value"] == 0.2
    assert report.data["compiler_settings"]["maximum_number_of_warmup_days"] == 80
    default = emitter_only(CompilerSettings())
    default._verified_weather = lambda _: building.climate
    assert default.compile(building)[1].run_id != report.run_id


def test_warmup_nonconvergence_has_its_own_failure_code(tmp_path):
    path = tmp_path / "eplusout.err"
    path.write_text(WARMUP_SEVERE)
    diagnostics = error_diagnostics(path)
    assert not diagnostics["accepted"]
    assert {m["category"] for m in diagnostics["messages"]} == {"warmup_convergence_failure"}
    assert engine_failure_code(diagnostics) == WARMUP_CONVERGENCE_FAILURE


def test_other_convergence_failures_stay_numerical():
    text = " ** Severe ** SimHVAC: Maximum iterations (20) exceeded; HVAC did not converge"
    assert category(text) == "convergence_failure"
    wetbulb = " ** Warning ** WetBulb not converged after max iterations during Warmup 3 times"
    assert category(wetbulb) == "convergence_failure"
    diagnostics = {
        "messages": [{"category": "convergence_failure", "approved": False}],
        "severe_count": 1,
    }
    assert engine_failure_code(diagnostics) == ENERGYPLUS_NUMERICAL_FAILURE
