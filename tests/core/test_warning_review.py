"""Regression coverage for conditional psychrometric warning acceptance."""

from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest

from epsm_core.diagnostics import error_diagnostics
from epsm_core.failures import WARNING_POLICY_REJECTION, engine_failure_code
from epsm_core.warning_review import (
    RANGE_SUMMARY,
    approve_validated_psychrometrics,
    psychrometric_review_pending,
)

MODEL = {
    "ZoneHVAC:IdealLoadsAirSystem": {
        "ideal": {"humidification_control_type": "None", "dehumidification_control_type": "None"}
    }
}
END = "EnergyPlus Completed Successfully-- 1 Warning; 0 Severe Errors"


def diagnostic(tmp_path, text):
    path = tmp_path / "test.err"
    path.write_text(text)
    return error_diagnostics(path)


def range_text(count=1, caller="PsyTwbFnTdbWPb"):
    return (
        f" ** Warning ** {RANGE_SUMMARY}\n ** ~~~ ** Routine={caller}, Environment=ANNUAL,\n"
        " ** ~~~ ** Input Temperature=-209.9\n"
        f" ** ~~~ ** This error occurred {count} total times;\n"
    )


def wet_text(final=0.04, count=1):
    return (
        " ** Warning ** WetBulb not converged after 101 iterations(PsyTwbFnTdbWPb)\n"
        " ** ~~~ ** Routine=Unknown, Environment=ANNUAL,\n ** ~~~ ** Input Temperature = 3.2\n ** ~~~ ** Input Humidity Ratio= 0.0023\n"
        f" ** ~~~ ** Input Pressure = 101325\n ** ~~~ ** Resultant Temperature= {final}\n"
        " ** Warning ** WetBulb not converged after max iterations(PsyTwbFnTdbWPb)\n"
        f" ** ~~~ ** This error occurred {count} total times;\n"
    )


def test_recurring_wetbulb_is_one_event_with_preserved_details(tmp_path):
    d = diagnostic(tmp_path, wet_text())
    assert len(d["messages"]) == d["warning_count"] == 1
    assert "Input Humidity Ratio" in d["messages"][0]["original_text"]
    assert not d["accepted"]
    assert psychrometric_review_pending(d, MODEL, END)


@pytest.mark.parametrize("text", [range_text(), wet_text(), range_text() + wet_text()])
def test_pending_is_not_approved_until_outputs_validate(tmp_path, text):
    d = diagnostic(tmp_path, text)
    assert psychrometric_review_pending(d, MODEL, END) and not d["accepted"]
    output = SimpleNamespace(
        hourly={
            "space_heating_demand_kwh": np.ones(8760),
            "Zone Mean Air Temperature::ZONE": np.full(8760, 21.0),
        }
    )
    report = SimpleNamespace(data={"zones": {"zone": {}}})
    with pytest.raises(ValueError, match="geometry"):
        approve_validated_psychrometrics(d, output, report)
    assert not d["accepted"]
    d["geometry_totals"] = "engine_area_volume_reconciled"
    approve_validated_psychrometrics(d, output, report)
    assert d["accepted"] and d["disposition"] == "accepted_with_warnings"
    assert all(m["original_text"] and m["exception_rule"] for m in d["messages"])


@pytest.mark.parametrize(
    "text",
    [
        range_text(21),
        range_text(caller="CorrectZoneHumRat"),
        wet_text(final=5.0),  # above the 3.2 C dry bulb: not a physical wet bulb
        wet_text(final=-12.5),  # more than 15 K below the dry bulb
        wet_text(count=4),
        " ** Warning ** HVAC solver not converged\n",
        range_text() + " ** Warning ** Very small surface area\n",
        range_text() + " ** Severe ** Invalid model\n",
        range_text() + " ** Fatal ** Failed\n",
    ],
)
def test_unreviewed_and_excessive_warnings_still_reject(tmp_path, text):
    assert not psychrometric_review_pending(diagnostic(tmp_path, text), MODEL, END)


def test_incomplete_engine_wrong_version_and_humidity_controls_reject(tmp_path):
    d = diagnostic(tmp_path, range_text())
    assert not psychrometric_review_pending(d, MODEL, "EnergyPlus Terminated")
    d["engine_version"] = "24.1"
    assert not psychrometric_review_pending(d, MODEL, END)
    d["engine_version"] = "24.2"
    model = deepcopy(MODEL)
    model["ZoneHVAC:IdealLoadsAirSystem"]["ideal"]["humidification_control_type"] = "Humidistat"
    assert not psychrometric_review_pending(d, model, END)
    d["process_returncode"] = 1
    assert not psychrometric_review_pending(d, MODEL, END)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -101.0, 201.0])
def test_invalid_final_temperatures_never_approve(tmp_path, bad):
    d = diagnostic(tmp_path, range_text())
    d["geometry_totals"] = "engine_area_volume_reconciled"
    output = SimpleNamespace(
        hourly={
            "space_heating_demand_kwh": np.ones(8760),
            "Zone Mean Air Temperature::ZONE": np.full(8760, bad),
        }
    )
    with pytest.raises(ValueError):
        approve_validated_psychrometrics(d, output, SimpleNamespace(data={"zones": {"zone": {}}}))
    assert not d["accepted"]


def test_warning_rejection_has_distinct_failure_code(tmp_path):
    d = diagnostic(tmp_path, " ** Warning ** Unknown notice\n")
    assert engine_failure_code(d) == WARNING_POLICY_REJECTION


@pytest.mark.energyplus
@pytest.mark.parametrize("enabled, invalid_output", [(True, False), (False, False), (True, True)])
def test_runner_validates_outputs_before_accepting_reviewed_warning(
    building, energyplus, tmp_path, monkeypatch, enabled, invalid_output
):
    """Inject a known warning into a real completed fixture to test runner ordering."""
    import epsm_core.runner as runner_module
    from epsm_core.runner import EnergyPlusRunner, SimulationError

    actual_process_run = runner_module.subprocess.run
    actual_read = runner_module.read_results
    reads = []

    def run_with_warning(command, *args, **kwargs):
        result = actual_process_run(command, *args, **kwargs)
        if "-d" in command and result.returncode == 0:
            directory = __import__("pathlib").Path(command[command.index("-d") + 1])
            with (directory / "eplusout.err").open("a") as stream:
                stream.write(range_text())
        return result

    def capture_read(*args, **kwargs):
        reads.append(args[3]["warning_review_pending"])
        if invalid_output:
            raise ValueError("Invalid output calendar fixture")
        return actual_read(*args, **kwargs)

    monkeypatch.setattr(runner_module.subprocess, "run", run_with_warning)
    monkeypatch.setattr(runner_module, "read_results", capture_read)
    directory = tmp_path / "simulation"
    runner = EnergyPlusRunner(energyplus)
    if enabled and not invalid_output:
        result = runner.run(building, directory, review_psychrometric_warnings=True)
        assert reads == [True]
        assert result.diagnostics["accepted"]
        assert result.diagnostics["disposition"] == "accepted_with_warnings"
        assert (directory / "result.json").exists()
    else:
        with pytest.raises(SimulationError):
            runner.run(building, directory, review_psychrometric_warnings=enabled)
        assert reads == ([True] if enabled else [])
        assert not (directory / "result.json").exists()
        if invalid_output:
            diagnostics = __import__("json").loads((directory / "diagnostics.json").read_text())
            assert not diagnostics["accepted"] and not diagnostics["warning_review_pending"]
            assert diagnostics["failure"] == "result_validation"


def test_signal_killed_engine_is_an_environment_failure():
    from epsm_core.failures import EXTERNAL_ENVIRONMENT_FAILURE

    assert engine_failure_code({"messages": [], "process_returncode": -9}) == EXTERNAL_ENVIRONMENT_FAILURE


def _vf(zone, tol, ideal, value):
    return {
        "category": "incomplete_view_factors",
        "approved": False,
        "severity": "warning",
        "occurrence_count": 1,
        "summary": "FixViewFactors: View factors not complete.",
        "original_text": (
            f' ** Warning ** FixViewFactors: View factors not complete. Check for bad surface descriptions or unenclosed zone="{zone}".\n'
            f" **   ~~~   ** Enforced reciprocity has tolerance (ideal is 0)=[{tol}], Row Sum (ideal is {ideal})=[{value}].\n"
        ),
    }


@pytest.mark.parametrize(
    "message, approved",
    [
        (_vf("PART_0_ATTIC_1_SPACE", 7.65e-3, 62, 62.01), True),
        (_vf("PART_0_ATTIC_1_SPACE", 3.0e-2, 62, 62.01), False),  # tolerance above 0.02
        (_vf("PART_0_ATTIC_1_SPACE", 7.65e-3, 62, 63.0), False),  # row sum 1.6 % off
        (_vf("PART_0_MAIN_0_SPACE", 7.65e-3, 62, 62.01), False),  # conditioned zone
    ],
)
def test_attic_view_factor_review(message, approved):
    from epsm_core.warning_review import review_attic_view_factors

    d = {"messages": [message], "accepted": False, "invalid_view_factor_count": 1}
    assert review_attic_view_factors(d) is approved
    assert d["accepted"] is approved
    assert (d["invalid_view_factor_count"] == 0) is approved


def test_signal_name_reports_the_stopping_signal():
    from epsm_core.failures import signal_name

    assert signal_name(9) == "SIGKILL"
    assert signal_name(250) == "SIG250"


def test_signal_killed_run_records_signal_and_model_size(monkeypatch, tmp_path):
    import json
    import subprocess

    import epsm_core.runner as runner_module
    import epsm_core.weather as weather_module
    from epsm_core.failures import EXTERNAL_ENVIRONMENT_FAILURE

    size = {"zones": 3, "heat_transfer_surfaces": 40}

    def write(spec, directory):
        directory.mkdir(parents=True)
        (directory / "model.epJSON").write_text("{}")
        (directory / "eplusout.err").write_text("")
        return SimpleNamespace(run_id="large", data={"model_size": size})

    runner = object.__new__(runner_module.EnergyPlusRunner)
    runner.compiler = SimpleNamespace(write=write, executable="fixture-engine")
    spec = SimpleNamespace(climate=SimpleNamespace(epw_path="unused.epw", calendar_year=2023))
    monkeypatch.setattr(weather_module, "validate_epw_calendar", lambda *args: {})
    monkeypatch.setattr(runner_module, "compiler_warning_conditions", lambda *args: {})
    monkeypatch.setattr(
        runner_module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=-9)
    )
    with pytest.raises(runner_module.SimulationError) as error:
        runner.run(spec, tmp_path / "killed")
    assert error.value.code == EXTERNAL_ENVIRONMENT_FAILURE
    d = json.loads((tmp_path / "killed" / "diagnostics.json").read_text())
    assert d["failure"] == "signal" and d["terminating_signal"] == "SIGKILL"
    assert d["process_returncode"] == -9 and d["model_size"] == size

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("fixture-engine", 1)

    monkeypatch.setattr(runner_module.subprocess, "run", timeout)
    with pytest.raises(runner_module.SimulationError):
        runner.run(spec, tmp_path / "slow", timeout_seconds=5)
    d = json.loads((tmp_path / "slow" / "diagnostics.json").read_text())
    assert d["failure"] == "timeout" and d["timeout_seconds"] == 5 and d["model_size"] == size
