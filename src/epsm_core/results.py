# File: results.py
# Purpose: Validated hourly EnergyPlus SQL results, retaining every requested signal.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-09-06 (documentation-header creation; not original file creation)
# Date modified: 2026-10-03
# Changelog:
#   2026-10-03 - Add documented calendar, operational and archetype-application support.
#   2026-09-11 - Validate lean SQL outputs and reconcile engine geometry and energy totals.
#   2026-09-06 - Document results interfaces, examples, constraints and processing rationale.

"""Validated hourly EnergyPlus SQL results, retaining every requested signal.

Notes
-----
SQL extraction excludes warmup and non-weather environments, checks every hourly
calendar and reconciles requested annual energy sums. Raw signals retain their reported
units; derived demand uses kWh. Required outputs and geometry totals must reconcile.

Examples
--------
Example::

    from epsm_core.results import SimulationResult

    result = SimulationResult("example", {}, {}, {}, {}, {})
"""

import sqlite3
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

import numpy as np

from epsm_core._logging import operation as logged_operation

from ._representation import bounded_summary
from .compiler import ENERGY_VARIABLES
from .failures import GEOMETRY_INVARIANT_FAILURE, MISSING_EXPECTED_OUTPUT, ResultValidationError
from .outputs import DEMAND_OUTPUTS
from .weather import hourly_axis


@dataclass(frozen=True)
class SimulationResult:
    """Validated hourly simulation data with scalar summaries and artifact references.

    Attributes
    ----------
    run_id : str
        Content-derived run identity including compiler, engine and physical inputs.
        Required at construction.
    scalars : dict[str, float]
        Named annual/aggregate results and execution metrics.  Required at construction.
    hourly : dict[str, np.ndarray]
        Named hourly NumPy arrays; original EnergyPlus signals retain their native units.
        Required at construction.
    units : dict[str, str]
        Unit labels keyed by signal/result name.  Required at construction.
    diagnostics : dict
        Structured acceptance decisions and original diagnostic evidence.  Required at
        construction.
    artifacts : dict[str, str]
        Explicit paths to retained output artifacts.  Required at construction.
    time_axis : np.ndarray | None
        Optional datetime64[h] local-standard-time hour-start labels.  Default: ``None``.

    Notes
    -----
    The dataclass is frozen, but contained dictionaries and arrays remain mutable; the
    runner adds downstream delivery/PV outputs after SQL parsing. Raw signals retain
    original units and derived energy arrays use kWh.

    Examples
    --------
    Example::

        from epsm_core.results import SimulationResult

        result = SimulationResult("example", {}, {}, {}, {}, {})
    """

    run_id: str
    scalars: dict[str, float]
    hourly: dict[str, np.ndarray]
    units: dict[str, str]
    diagnostics: dict
    artifacts: dict[str, str]
    time_axis: np.ndarray | None = None

    def __repr__(self):
        heating = self.scalars.get("space_heating_demand_kwh")
        summary = bounded_summary(
            type(self).__name__, run_id=str(self.run_id)[:16],
            space_heating_kwh=None if heating is None else round(float(heating)),
            scalars=len(self.scalars), hourly=len(self.hourly))
        return f"{summary}; try result.table()"

    __str__ = __repr__

    def table(self):
        """Return the annual results as one readable row.

        Returns
        -------
        pandas.DataFrame
            One row for this run: ``run_id``, then each annual scalar rounded to
            one decimal. Column names carry their units, as in ``scalars``.

        Raises
        ------
        ImportError
            pandas is not installed (``pip install 'epsm_core[results]'``).
        """
        pd = _pandas()
        row = {"run_id": self.run_id}
        row.update({name: None if value is None else round(float(value), 1)
                    for name, value in self.scalars.items()})
        return pd.DataFrame([row])

    def to_dataframe(self):
        """Return every hourly series, unrounded, one row per hour.

        Returns
        -------
        pandas.DataFrame
            Indexed by the hour-start time axis when present; one column per
            hourly series, in the units given by ``units``.

        Raises
        ------
        ImportError
            pandas is not installed (``pip install 'epsm_core[results]'``).
        """
        pd = _pandas()
        index = None
        if self.time_axis is not None:
            index = pd.DatetimeIndex(np.asarray(self.time_axis, dtype="datetime64[h]"), name="time")
        return pd.DataFrame({name: np.asarray(values, dtype=float)
                             for name, values in self.hourly.items()}, index=index)

    def plot(self, kind="monthly", *, signal="space_heating_demand_kwh", ax=None):
        """Draw one hourly signal; see ``epsm_core.plotting.plot_result``.

        Returns
        -------
        matplotlib.figure.Figure
            Monthly sums (``kind="monthly"``) or the hourly series (``"hourly"``).
        """
        from .plotting import plot_result

        return plot_result(self, kind, signal=signal, ax=ax)

    def export(self, path):
        """Write the result to a file; the extension chooses the format.

        Parameters
        ----------
        path : path-like
            ``.json`` writes ``to_dict()``; ``.csv`` writes the hourly table;
            ``.xlsx`` writes ``annual`` and ``hourly`` sheets (needs openpyxl).

        Returns
        -------
        pathlib.Path
            The file written.

        Raises
        ------
        ValueError
            The extension is not ``.json``, ``.csv`` or ``.xlsx``.
        """
        import json

        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == ".json":
            path.write_text(json.dumps(self.to_dict(), indent=2, allow_nan=False) + "\n")
        elif suffix == ".csv":
            self.to_dataframe().to_csv(path)
        elif suffix == ".xlsx":
            pd = _pandas()
            annual = pd.DataFrame([{"run_id": self.run_id, **self.scalars}])
            with pd.ExcelWriter(path) as writer:
                annual.to_excel(writer, sheet_name="annual", index=False)
                self.to_dataframe().to_excel(writer, sheet_name="hourly")
        else:
            raise ValueError(f"Cannot export to {path.suffix!r}; use .json, .csv or .xlsx")
        return path

    def to_dict(self):
        """Return JSON-ready data in the ``epsm.simulation_result/1`` format.

        Returns
        -------
        dict
            Plain lists, numbers and strings, described by
            ``epsm_core.schemas.simulation_result_schema()``. Values that are not
            finite become None; NumPy types, tuples and paths in diagnostics become
            JSON numbers, lists and strings.

        Examples
        --------
        >>> from epsm_core import SimulationResult
        >>> SimulationResult("example", {"a": 1.0}, {}, {}, {}, {}).to_dict()["run_id"]
        'example'
        """
        from .schemas import SIMULATION_RESULT_SCHEMA

        axis = None if self.time_axis is None else [
            str(value) for value in np.asarray(self.time_axis, dtype="datetime64[h]")]
        return {
            "schema": SIMULATION_RESULT_SCHEMA,
            "run_id": str(self.run_id),
            "scalars": {str(k): _json_value(v) for k, v in self.scalars.items()},
            "hourly": {str(k): [_json_value(v) for v in np.asarray(values).tolist()]
                       for k, values in self.hourly.items()},
            "units": {str(k): str(v) for k, v in self.units.items()},
            "diagnostics": _json_value(self.diagnostics),
            "artifacts": {str(k): str(v) for k, v in self.artifacts.items()},
            "time_axis": axis,
        }

    @classmethod
    def from_dict(cls, data):
        """Rebuild a result from ``to_dict()`` data.

        Parameters
        ----------
        data : dict
            Data in the ``epsm.simulation_result/1`` format.

        Returns
        -------
        SimulationResult
            Hourly series as float arrays (None becomes NaN) and the time axis as
            ``datetime64[h]``.

        Raises
        ------
        ValueError
            The data is in another format.
        """
        from .schemas import SIMULATION_RESULT_SCHEMA

        if data.get("schema") != SIMULATION_RESULT_SCHEMA:
            raise ValueError(f"Expected {SIMULATION_RESULT_SCHEMA} result data")
        axis = data.get("time_axis")
        return cls(
            data["run_id"],
            {k: float("nan") if v is None else v for k, v in data["scalars"].items()},
            {k: np.array([np.nan if v is None else v for v in values], dtype=float)
             for k, values in data["hourly"].items()},
            dict(data["units"]), dict(data["diagnostics"]), dict(data["artifacts"]),
            None if axis is None else np.array(axis, dtype="datetime64[h]"),
        )


def _pandas():
    try:
        import pandas as pd
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise ImportError("Result tables need pandas: pip install 'epsm_core[results]'") from error
    return pd


def _json_value(value):
    """Convert diagnostics and numbers to plain JSON values."""
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_value(v) for v in value]
    if isinstance(value, np.ndarray):
        return [_json_value(v) for v in value.tolist()]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, np.datetime64):
        return str(value)
    return str(value)


@logged_operation("simulation.results.read")
def read_results(sql_path, spec, report, diagnostics):
    """Read and reconcile annual and hourly EnergyPlus SQL signals.

    Parameters
    ----------
    sql_path : str or Path
        Completed EnergyPlus SQLite output file.
    spec : BuildingSpec
        Validated building input; geometry-only helpers also accept an object exposing the
        fields they consume.
    report : CompilationReport or dict
        Compilation metadata; SQL/compiler consumers use CompilationReport, scene_data uses
        its decoded data mapping.
    diagnostics : dict
        Structured acceptance decisions and original diagnostic evidence.

    Returns
    -------
    SimulationResult
        Original signals plus derived energy totals and time axis.

    Raises
    ------
    ValueError
        Rejected conditions include missing outputs, invalid calendars and geometry totals.

    Notes
    -----
    Requires a completed SQL artifact, matching specification and CompilationReport. Warmup
    and non-weather environments are excluded. Every hourly signal must cover the exact
    calendar; Joules are converted to kWh and annual sums checked at relative 0.001
    tolerance.

    Examples
    --------
    Supply a validated BuildingSpec as ``building``; the matching CompilationReport as
    ``report``; parsed diagnostic evidence as ``diagnostics``. Replace example paths with
    existing local inputs; output paths must be writable.

    Example::

        from epsm_core.results import read_results

        result = read_results("output/run/eplusout.sql", building, report, diagnostics)
    """

    # 1. Read and reconcile annual and hourly EnergyPlus SQL signals.
    from datetime import datetime, timedelta

    hourly, units, annual = {}, {}, {}
    axis = hourly_axis(spec.climate.calendar_year)
    start = datetime(spec.climate.calendar_year, 1, 1)
    # Compare the exact SQL calendar for every signal without repeatedly converting
    # millions of Python datetimes in detailed multi-zone models.
    expected_calendar = []
    for hour in range(spec.climate.hours_in_year):
        stamp = start + timedelta(hours=hour)
        expected_calendar.append((stamp.month, stamp.day, stamp.hour + 1, 0, 60))
    # 2. Select weather-run rows only, excluding warmup and preserving per-signal time order.
    # NOTE: sqlite3 can create a missing path; callers must supply an existing completed SQL file.
    with sqlite3.connect(Path(sql_path).resolve().as_uri() + "?mode=ro", uri=True) as db:
        definitions = {
            row[0]: row[1:]
            for row in db.execute(
                "SELECT ReportDataDictionaryIndex, Name, KeyValue, Units, ReportingFrequency FROM ReportDataDictionary WHERE IsMeter=0"
            ).fetchall()
        }
        rows = db.execute(
            """SELECT d.ReportDataDictionaryIndex,d.Value,t.Month,t.Day,t.Hour,t.Minute,t.Interval FROM ReportData d JOIN Time t ON t.TimeIndex=d.TimeIndex
                JOIN EnvironmentPeriods e ON e.EnvironmentPeriodIndex=t.EnvironmentPeriodIndex
                WHERE COALESCE(t.WarmupFlag,0)=0 AND e.EnvironmentType=3
                ORDER BY d.ReportDataDictionaryIndex,t.TimeIndex"""
        )
        for index, grouped in groupby(rows, key=lambda r: r[0]):
            records = list(grouped)
            values = np.array([r[1] for r in records], dtype=float)
            if index not in definitions:
                continue
            name, key, unit, frequency = definitions[index]
            signal = f"{name}::{key}"
            if frequency.lower() == "hourly":
                if len(values) != spec.climate.hours_in_year or not np.isfinite(values).all():
                    raise ValueError(f"Invalid hourly signal {signal}: {len(values)} samples")
                if any(row[2:] != expected for row, expected in zip(records, expected_calendar)):
                    raise ValueError(
                        f"Missing, repeated, non-hourly or unordered calendar hours: {signal}"
                    )
                hourly[signal], units[signal] = values, unit
            elif frequency.lower() in ("run period", "runperiod"):
                annual[name] = annual.get(name, 0) + values.sum()
    # 3. Require actual hourly output before deriving aggregate demand.
    if not hourly:
        raise ResultValidationError(MISSING_EXPECTED_OUTPUT, "SQL contains no hourly results")
    for obj in report.data.get("simulation_configuration", {}).get("Output:Variable", {}).values():
        if obj["reporting_frequency"] == "Hourly" and not any(
            name.upper() == obj["variable_name"].upper()
            and (obj["key_value"] == "*" or key.upper() == obj["key_value"].upper())
            for name, key in (signal.split("::", 1) for signal in hourly)
        ):
            raise ResultValidationError(
                MISSING_EXPECTED_OUTPUT, f"Missing expected EnergyPlus output: {obj}"
            )
    for request in report.data.get("compiler_settings", {}).get("hourly_outputs", []):
        if not any(
            name.upper() == request["name"].upper()
            and (request["key"] == "*" or key.upper() == request["key"].upper())
            for name, key in (signal.split("::", 1) for signal in hourly)
        ):
            raise ResultValidationError(
                MISSING_EXPECTED_OUTPUT, f"Missing requested EnergyPlus output: {request}"
            )
    # 4. Convert Joules to kWh and independently reconcile annual totals for each demand signal.
    scalar = {}
    for name, output in zip(
        ENERGY_VARIABLES, DEMAND_OUTPUTS
    ):
        signals = [v for k, v in hourly.items() if k.startswith(name + "::")]
        if not signals:
            raise ResultValidationError(
                MISSING_EXPECTED_OUTPUT, f"Missing required EnergyPlus signal: {name}"
            )
        values = np.sum(signals, axis=0) / 3.6e6
        if np.any(values < -1e-6):
            raise ValueError(f"Negative energy in {name}")
        total = float(values.sum())
        if name not in annual or not np.isclose(total, annual[name] / 3.6e6, rtol=0.001, atol=1e-6):
            raise ValueError(f"Annual/hourly disagreement for {name}")
        scalar[output + "_kwh"] = total
        if output != "dhw_load":
            scalar["peak_hourly_average_" + output + "_kw"] = float(values.max())
        scalar[output + "_eui_kwh_m2"] = total / report.data["conditioned_floor_area_m2"]
        units[output + "_eui_kwh_m2"] = "kWh/m2"
        if output != "dhw_load":
            units["peak_hourly_average_" + output + "_kw"] = "kW"
        hourly[output + "_kwh"] = values
        units[output + "_kwh"] = "kWh"
    scalar["ideal_thermal_load_kwh"] = scalar["space_heating_demand_kwh"] + scalar["dhw_load_kwh"]
    scalar["ideal_thermal_load_eui_kwh_m2"] = (
        scalar["ideal_thermal_load_kwh"] / report.data["conditioned_floor_area_m2"]
    )
    units["ideal_thermal_load_eui_kwh_m2"] = "kWh/m2"
    hourly["ideal_thermal_load_kwh"] = hourly["space_heating_demand_kwh"] + hourly["dhw_load_kwh"]
    units["ideal_thermal_load_kwh"] = "kWh"
    # 5. Independently reconcile the engine's initialized geometry with the compiler.
    with sqlite3.connect(Path(sql_path).resolve().as_uri() + "?mode=ro", uri=True) as db:
        engine_zones = {
            name.upper(): (volume, area)
            for name, volume, area in db.execute("SELECT ZoneName,Volume,FloorArea FROM Zones")
        }
        for zone, expected in report.data["zones"].items():
            if zone.upper() not in engine_zones or not np.allclose(
                engine_zones[zone.upper()],
                (expected["volume_m3"], expected["floor_area_m2"]),
                rtol=1e-8,
                atol=1e-6,
            ):
                raise ResultValidationError(
                    GEOMETRY_INVARIANT_FAILURE,
                    f"EnergyPlus area/volume differs from compiler: {zone}",
                )
        engine_surfaces = {
            name.upper(): area
            for name, area in db.execute("SELECT SurfaceName,GrossArea FROM Surfaces")
        }
        for name, expected in report.data["surfaces"].items():
            if name.upper() not in engine_surfaces or not np.isclose(
                engine_surfaces[name.upper()], expected["area_m2"], rtol=1e-8, atol=1e-6
            ):
                raise ResultValidationError(
                    GEOMETRY_INVARIANT_FAILURE,
                    f"EnergyPlus surface area differs from compiler: {name}",
                )
        for mass in report.data.get("internal_mass", []):
            for face in ("a", "b"):
                name = (mass["name"] + "_" + face).upper()
                if name not in engine_surfaces or not np.isclose(
                    engine_surfaces[name], mass["area_m2"], rtol=1e-8, atol=1e-6
                ):
                    raise ResultValidationError(
                        GEOMETRY_INVARIANT_FAILURE,
                        f"EnergyPlus thermal mass area differs from compiler: {name}",
                    )
    # Calendar-resolved monthly totals expose seasonal mismatch without fitting it away.
    months = axis.astype("datetime64[M]").astype(int) % 12 + 1
    diagnostics["monthly_energy_kwh"] = {
        name: [float(values[months == month].sum()) for month in range(1, 13)]
        for name, values in hourly.items()
        if name in ("space_heating_demand_kwh", "cooling_demand_kwh", "dhw_load_kwh")}
    reference_area = report.data.get("load_reference_area_m2", spec.load_reference_area_m2
                                     or report.data["conditioned_floor_area_m2"])
    scalar["space_heating_eui_on_load_reference_area_kwh_m2"] = scalar["space_heating_demand_kwh"] / reference_area
    diagnostics["load_reference_area_m2"] = reference_area
    diagnostics["geometry_totals"] = "engine_area_volume_reconciled"
    # 6. Ground-conduction evidence is optional and never inferred when absent.
    ground_names = {f["surface"].upper() for f in report.data["ground_surfaces"]}
    ground = [
        v / 3.6e6
        for key, v in hourly.items()
        if key.startswith("Surface Inside Face Conduction Heat Transfer Energy::")
        and key.split("::", 1)[1] in ground_names
    ]
    # Ground transfer is validation-only. Report it only with complete evidence.
    if ground and len(ground) == len(ground_names):
        scalar["annual_absolute_ground_transfer_kwh"] = float(sum(np.abs(v).sum() for v in ground))
    temperatures = [v for key, v in hourly.items() if key.startswith("Zone Mean Air Temperature::")]
    if temperatures:
        scalar["maximum_hourly_average_zone_temperature_c"] = float(
            max(v.max() for v in temperatures)
        )
        units["maximum_hourly_average_zone_temperature_c"] = "C"
    for variable, output in (
        ("Zone Heating Setpoint Not Met Time", "heating_unmet_zone_hours"),
        ("Zone Cooling Setpoint Not Met Time", "cooling_unmet_zone_hours"),
    ):
        if variable in annual:
            scalar[output] = float(annual[variable])
    return SimulationResult(
        report.run_id,
        scalar,
        hourly,
        units,
        diagnostics,
        {"sql": str(sql_path), "err": str(Path(sql_path).with_suffix(".err"))},
        time_axis=axis,
    )
