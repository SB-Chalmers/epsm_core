# File: delivery.py
# Purpose: Hourly exhaust-air heat-pump accounting downstream of EnergyPlus demand.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-09-06 (documentation-header creation; not original file creation)
# Date modified: 2026-12-14
# Changelog:
#   2026-12-14 - Add apply_delivery, the shared delivery and PV step for every engine.
#   2026-10-03 - Add documented calendar, operational and archetype-application support.
#   2026-09-06 - Document delivery interfaces, examples, constraints and processing rationale.

"""Delivery and PV accounting downstream of any engine's thermal demand.

Notes
-----
``apply_delivery`` is the one step every engine calls after its thermal demand is
accepted: exhaust-air heat pump (FVP), declared space-heat delivery and PVWatts
generation. Engines supply hourly demand, exhaust temperature and conditioned
reference areas; the accounting itself does not depend on the engine.

Ideal heating and DHW demands are converted downstream into exhaust-air heat-
pump and backup inputs. Arrays represent one-hour intervals. Available source heat is
sensible-only, with constant COP and explicitly chosen load priority.

Examples
--------
Supply a validated BuildingSpec as ``building``.

Example::

    from epsm_core.delivery import fvp_delivery

    delivery = fvp_delivery(building, [2.0], [1.0], [21.0])
"""

import numpy as np

__all__ = ["apply_delivery", "fvp_delivery"]


def fvp_delivery(spec, heating_kwh, dhw_kwh, exhaust_temperature_c):
    """Allocate hourly exhaust-air heat-pump output between heating and hot water.

    Parameters
    ----------
    spec : BuildingSpec
        Validated building input; geometry-only helpers also accept an object exposing the
        fields they consume.
    heating_kwh : array_like
        Nonnegative demand per one-hour interval in kWh; inputs must broadcast together.
    dhw_kwh : array_like
        Nonnegative demand per one-hour interval in kWh; inputs must broadcast together.
    exhaust_temperature_c : array_like
        Hourly exhaust-air temperature in degrees Celsius, broadcast with demand.

    Returns
    -------
    dict
        Broadcast arrays for FVP heat, electricity, backup input and extracted heat, in kWh.

    Notes
    -----
    Returns an empty mapping when FVP is absent. Assumes one-hour intervals, nonnegative
    demands and constant COP; only sensible exhaust heat is recovered. No timestep-duration
    conversion or input clipping is supplied.

    Examples
    --------
    Supply a validated BuildingSpec as ``building``.

    Example::

        from epsm_core.delivery import fvp_delivery

        delivery = fvp_delivery(building, [2.0], [1.0], [21.0])
    """

    # 1. Allocate hourly exhaust-air heat-pump output between heating and hot water.
    fvp = spec.delivery.fvp
    if fvp is None:
        return {}
    heating, dhw, temp = np.broadcast_arrays(heating_kwh, dhw_kwh, exhaust_temperature_c)
    reference_area = spec.load_reference_area_m2 or spec.geometry.conditioned_floor_area_m2
    flow_m3_s = spec.airflow.mechanical_vent_l_s_m2 * reference_area / 1000
    # Sensible-only evaporator availability. Latent recovery is deliberately not invented.
    source_kw = 1.2 * 1006 * flow_m3_s * np.maximum(temp - fvp.exhaust_min_temperature_c, 0) / 1000
    available = np.minimum(fvp.capacity_kw, source_kw / (1 - 1 / fvp.cop))
    first, second = (dhw, heating) if fvp.dhw_priority else (heating, dhw)
    supplied_first = np.minimum(first, available)
    supplied_second = np.minimum(second, np.maximum(available - supplied_first, 0))
    produced = supplied_first + supplied_second
    return {
        "fvp_heat_kwh": produced,
        "fvp_electricity_kwh": produced / fvp.cop,
        "backup_input_kwh": (heating + dhw - produced) / fvp.backup_efficiency,
        "fvp_extracted_heat_kwh": produced * (1 - 1 / fvp.cop),
    }


def apply_delivery(
    spec,
    *,
    space_heating_kwh,
    dhw_kwh=None,
    exhaust_temperature_c=None,
    reference_area_m2=None,
    airflows=(),
):
    """Add heat-pump, heating-delivery and PV energy to one engine's hourly demand.

    Parameters
    ----------
    spec : BuildingSpec
        Validated building input. ``spec.delivery`` and ``spec.renewables`` decide
        which parts run; a building without them returns an empty mapping.
    space_heating_kwh : array_like
        Finite nonnegative ideal space-heating demand per one-hour interval in kWh,
        one complete calendar year.
    dhw_kwh : array_like, optional
        Domestic hot-water demand per one-hour interval in kWh. Required with FVP.
        With heating delivery and no FVP, the heating system also heats the hot
        water: its carrier input is the demand divided by the efficiency and any
        heat-pump COP, with no distribution loss.
    exhaust_temperature_c : array_like, optional
        Hourly exhaust-air temperature in degrees Celsius, normally the floor-area
        weighted air temperature of the conditioned zones. Required with FVP.
    reference_area_m2 : float, optional
        Load reference area in square metres used for net distribution losses.
        Defaults to ``spec.load_reference_area_m2``, then the conditioned floor area.
    airflows : iterable of (float, AirflowSpec)
        Load reference area and validated airflow of each conditioned zone or
        domain. Used only for ventilation fan electricity.

    Returns
    -------
    dict of str to numpy.ndarray
        Hourly kWh arrays. FVP adds ``fvp_heat_kwh``, ``fvp_electricity_kwh``,
        ``backup_input_kwh`` and ``fvp_extracted_heat_kwh``. Heating delivery adds
        ``space_heating_carrier_input_kwh``, ``net_distribution_loss_kwh``,
        ``dhw_carrier_input_kwh`` when ``dhw_kwh`` is given without FVP, and,
        with a declared fan power, ``ventilation_fan_electricity_kwh``. PV adds
        ``pv_generation_kwh``, summed over every declared system.

    Raises
    ------
    ValueError
        FVP inputs are missing, demand is not a finite nonnegative full year, a
        nonzero distribution loss has no active schedule, or PVWatts output fails
        validation.
    ImportError
        PV systems are declared but ``epsm_core[pv]`` is not installed.

    Notes
    -----
    The parts are independent: FVP and heating delivery both read the ideal
    space-heating demand, and PV reads only the weather file. Engines add every
    returned array to their hourly results in kWh and sum it for annual values.
    Reduced engines that solve several domains call this once for the whole
    building, so FVP capacity and PV systems are counted once.

    Examples
    --------
    Supply a validated BuildingSpec as ``building`` and one year of hourly demand.

    Example::

        from epsm_core import apply_delivery

        extra = apply_delivery(
            building,
            space_heating_kwh=heating,
            dhw_kwh=dhw,
            exhaust_temperature_c=indoor,
        )
        result.hourly.update(extra)
    """
    from .heating_delivery import _heating_delivery
    from .pv import run_pvwatts

    output = {}
    if spec.delivery.fvp:
        if dhw_kwh is None or exhaust_temperature_c is None:
            raise ValueError("FVP delivery needs dhw_kwh and exhaust_temperature_c")
        output.update(fvp_delivery(spec, space_heating_kwh, dhw_kwh, exhaust_temperature_c))
    if spec.delivery.heating:
        if reference_area_m2 is None:
            reference_area_m2 = (
                spec.load_reference_area_m2 or spec.geometry.conditioned_floor_area_m2
            )
        output.update(_heating_delivery(spec, space_heating_kwh, reference_area_m2, airflows))
        if dhw_kwh is not None and not spec.delivery.fvp:
            output["dhw_carrier_input_kwh"] = _dhw_carrier_input(spec, dhw_kwh)
    if spec.renewables.pv_systems:
        generation = np.zeros(spec.climate.hours_in_year)
        for pv in spec.renewables.pv_systems:
            generation += run_pvwatts(pv, spec.climate)["pv_hourly_kwh"]
        output["pv_generation_kwh"] = generation
    return output


def _dhw_carrier_input(spec, dhw_kwh):
    """Hot-water demand bought through the declared heating system, per hour."""
    delivery = spec.delivery.heating
    demand = np.asarray(dhw_kwh, dtype=float)
    if (
        demand.shape != (spec.climate.hours_in_year,)
        or not np.isfinite(demand).all()
        or (demand < 0).any()
    ):
        raise ValueError("Hot-water demand must be a finite nonnegative full hourly year")
    cop = (
        np.asarray(delivery.heat_pump_cop.hourly(spec.climate.calendar_year))
        if delivery.heat_pump_cop is not None
        else 1
    )
    return demand / delivery.efficiency / cop
