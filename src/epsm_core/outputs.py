# File: outputs.py
# Purpose: Discover owned result names and conditional availability without EnergyPlus.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 EPSM Development contributors
# Date created: 2026-10-21
"""Public output contracts, separate from physical calculations and engine execution.

Only outputs guaranteed by Core's result interpreter appear as available.
Additional free-text EnergyPlus variable requests remain unverified until the
engine's output dictionary establishes their existence, key scope and units.
"""

from __future__ import annotations

DEMAND_OUTPUTS = ("space_heating_demand", "cooling_demand", "dhw_load")
FORMAT = "epsm-output-capabilities/1"

# Plain-English label and one-sentence description for each quantity. Interfaces
# show these instead of the code name, so they must say what Core computes.
_QUANTITIES = {
    "space_heating_demand": (
        "Space heating demand",
        "Heat the building's heating system must supply to keep the rooms at their "
        "heating set point.",
    ),
    "cooling_demand": (
        "Cooling demand",
        "Heat the cooling system must remove to keep the rooms at their cooling set point.",
    ),
    "dhw_load": (
        "Domestic hot water demand",
        "Heat needed to warm the building's domestic hot water.",
    ),
    "ideal_thermal_load": (
        "Heating and hot water demand",
        "Space heating demand plus domestic hot water demand.",
    ),
}
_LABELS = {
    "maximum_hourly_average_zone_temperature_c": (
        "Highest room temperature",
        "Highest hourly average air temperature reached in any zone during the run.",
    ),
    "space_heating_carrier_input_kwh": (
        "Energy bought for space heating",
        "Energy the heating system draws from its carrier, after distribution losses, "
        "efficiency and any heat pump COP.",
    ),
    "dhw_carrier_input_kwh": (
        "Energy bought for hot water",
        "Energy the heating system draws from its carrier to heat domestic hot water, "
        "after efficiency and any heat pump COP.",
    ),
    "net_distribution_loss_kwh": (
        "Heat distribution losses",
        "Heat lost from pipes and ducts between the heat source and the rooms.",
    ),
    "ventilation_fan_electricity_kwh": (
        "Ventilation fan electricity",
        "Electricity used by the mechanical ventilation fans.",
    ),
    "fvp_heat_kwh": (
        "Exhaust-air heat pump heat",
        "Heat the exhaust-air heat pump delivers to space heating and hot water.",
    ),
    "fvp_electricity_kwh": (
        "Exhaust-air heat pump electricity",
        "Electricity used by the exhaust-air heat pump's compressor.",
    ),
    "backup_input_kwh": (
        "Backup heater energy",
        "Energy bought for the backup heater that covers what the exhaust-air heat pump "
        "cannot.",
    ),
    "fvp_extracted_heat_kwh": (
        "Heat recovered from exhaust air",
        "Heat the exhaust-air heat pump extracts from the outgoing ventilation air.",
    ),
    "pv_generation_kwh": (
        "Solar electricity generation",
        "Electricity produced by the building's declared PV systems.",
    ),
}
for _base, (_label, _description) in _QUANTITIES.items():
    _LABELS[_base + "_kwh"] = (_label, _description)
    _LABELS[_base + "_eui_kwh_m2"] = (
        _label + " per floor area",
        f"Annual {_label[0].lower() + _label[1:]} divided by the conditioned floor area.",
    )
    _LABELS["peak_hourly_average_" + _base + "_kw"] = (
        "Peak " + _label[0].lower() + _label[1:],
        f"Highest hourly average {_label[0].lower() + _label[1:]} during the run.",
    )


def output_label(name):
    """Return the plain-English ``(label, description)`` of a Core output name.

    Parameters
    ----------
    name : str
        Normalized output name or ``"Zone Mean Air Temperature::ZONE"`` key.

    Returns
    -------
    tuple of str
        Short label and one-sentence description.

    Raises
    ------
    KeyError
        The name is not one Core describes.
    """
    if name.startswith("Zone Mean Air Temperature::"):
        zone = name.split("::", 1)[1]
        return (
            f"Room temperature, {zone}",
            f"Hourly average air temperature in zone {zone}.",
        )
    return _LABELS[name]


def _rows(
    name, unit, *, available=True, reason=None, resolutions=("hourly", "annual"), level="building"
):
    label, description = output_label(name)
    return [
        dict(
            name=name,
            label=label,
            description=description,
            resolution=resolution,
            level=level,
            unit=unit,
            available=bool(available),
            **({"reason": reason} if reason else {}),
        )
        for resolution in resolutions
    ]


# Products calculated from a result after the run, not fields of the engine result.
DERIVED_OUTPUTS = (
    dict(
        name="delivered_energy",
        label="Delivered energy by carrier",
        description=(
            "Energy bought from each carrier (district heating, electricity, fuel), "
            "with PV used on site netted hour by hour."
        ),
        resolutions=["hourly", "annual"],
        level="building",
        unit="kWh",
        source="epsm_core.delivered_energy",
        requires=["space_heating_carrier_input_kwh or fvp_electricity_kwh"],
        reason="Requires explicit heating or FVP delivery",
    ),
)


def delivery_output_capabilities(building=None):
    """Describe the fields of the shared delivery step without calculating.

    Parameters
    ----------
    building : epsm_core.Building, optional
        Already loaded authoring model. Missing delivery remains unavailable.

    Returns
    -------
    list of dict
        Names, hourly/annual resolutions, building scope, kWh units and explicit
        availability for space-heat delivery, fan electricity, FVP and PV: every
        field ``apply_delivery`` can return. RC uses this same public contract.
    """
    hvac = getattr(building, "hvac", None)
    heating = hvac.delivery.heating if hvac is not None else None
    result = []
    for name in ("space_heating_carrier_input_kwh", "net_distribution_loss_kwh"):
        result.extend(
            _rows(
                name,
                "kWh",
                available=heating is not None,
                reason=None if heating is not None else "Requires explicit heating delivery",
            )
        )
    fvp_declared = hvac is not None and hvac.delivery.fvp is not None
    dhw = heating is not None and not fvp_declared
    result.extend(
        _rows(
            "dhw_carrier_input_kwh",
            "kWh",
            available=dhw,
            reason=None
            if dhw
            else "Requires explicit heating delivery without an exhaust-air heat pump",
        )
    )
    fan = heating is not None and heating.specific_fan_power_w_per_l_s is not None
    result.extend(
        _rows(
            "ventilation_fan_electricity_kwh",
            "kWh",
            available=fan,
            reason=None if fan else "Requires explicit specific fan power",
        )
    )
    fvp = hvac is not None and hvac.delivery.fvp is not None
    for name in (
        "fvp_heat_kwh",
        "fvp_electricity_kwh",
        "backup_input_kwh",
        "fvp_extracted_heat_kwh",
    ):
        result.extend(
            _rows(
                name, "kWh", available=fvp, reason=None if fvp else "Requires explicit FVP delivery"
            )
        )
    pv = hvac is not None and bool(hvac.renewables.pv_systems)
    result.extend(
        _rows(
            "pv_generation_kwh",
            "kWh",
            available=pv,
            reason=None if pv else "Requires a declared PV system",
        )
    )
    return result


def output_capabilities(building=None, *, weather=None, settings=None):
    """Discover EnergyPlus result contracts without starting or compiling an engine.

    Parameters
    ----------
    building : epsm_core.Building, optional
        Loaded physical inputs, used for conditional delivery/PV and zone names.
    weather : epsm_core.Weather, optional
        Inspected calendar metadata. Together with a complete Building this
        resolves exact native zone-temperature keys through public resolution.
    settings : CompilerSettings or dict, optional
        Explicit additional hourly requests. Free-text requests are retained in
        ``unverified_requests`` and never advertised as guaranteed outputs.

    Returns
    -------
    dict
        Versioned ``outputs`` descriptors and calendar support. Each descriptor
        states the exact name, a plain-English ``label`` and ``description``,
        resolution, level, unit and availability. ``derived_outputs`` lists
        products calculated after the run, such as ``delivered_energy``, with the
        function that computes them. The catalogue does not guarantee successful
        numerical execution or weather accuracy.

    Examples
    --------
    >>> rows = output_capabilities()["outputs"]
    >>> next(row["unit"] for row in rows if row["name"] == "space_heating_demand_kwh")
    'kWh'
    """
    from .compiler import OUTPUT_VARIABLES
    from .settings import CompilerSettings

    settings = (
        settings
        if isinstance(settings, CompilerSettings)
        else CompilerSettings.model_validate(settings or {})
    )
    outputs = []
    for name in DEMAND_OUTPUTS:
        outputs.extend(_rows(name + "_kwh", "kWh"))
        outputs.extend(_rows(name + "_eui_kwh_m2", "kWh/m2", resolutions=("annual",)))
        if name != "dhw_load":
            outputs.extend(
                _rows("peak_hourly_average_" + name + "_kw", "kW", resolutions=("annual",))
            )
    outputs.extend(_rows("ideal_thermal_load_kwh", "kWh"))
    outputs.extend(_rows("ideal_thermal_load_eui_kwh_m2", "kWh/m2", resolutions=("annual",)))
    outputs.extend(_rows("maximum_hourly_average_zone_temperature_c", "C", resolutions=("annual",)))
    outputs.extend(delivery_output_capabilities(building))
    hvac = getattr(building, "hvac", None)
    fvp = hvac is not None and hvac.delivery.fvp is not None
    unresolved, zone_names = [], set()
    if building is not None and weather is not None:
        try:
            resolved = building.resolve(weather)
            zone_names = {name.upper() for name in resolved.zones}
            for name in resolved.zones:
                outputs.extend(
                    _rows(
                        f"Zone Mean Air Temperature::{name.upper()}",
                        "C",
                        resolutions=("hourly",),
                        level="zone",
                    )
                )
        except (TypeError, ValueError, OSError) as error:
            unresolved.append(str(error))
    heating = hvac is not None and hvac.delivery.heating is not None
    derived = []
    for row in DERIVED_OUTPUTS:
        row = dict(row, requires=list(row["requires"]), resolutions=list(row["resolutions"]))
        row["available"] = heating or fvp
        if row["available"]:
            del row["reason"]
        derived.append(row)
    return dict(
        format=FORMAT,
        engine="energyplus",
        outputs=outputs,
        derived_outputs=derived,
        calendar={"supports_leap": True, "reference": "selected Core calendar"},
        unverified_requests=[
            request.model_dump(mode="json")
            for request in settings.hourly_outputs
            if not (
                request.key == "*" and request.name in {name.upper() for name in OUTPUT_VARIABLES}
            )
            and not (request.name == "ZONE MEAN AIR TEMPERATURE" and request.key in zone_names)
        ],
        unresolved_native_outputs=unresolved,
    )


RELEASE_ENGINES = ("energyplus",)


def release_output_capabilities(engine="energyplus"):
    """Return the building-independent catalogue published with each Core release.

    Parameters
    ----------
    engine : {"energyplus"}
        Engine whose result contract Core describes.

    Returns
    -------
    dict
        ``output_capabilities()`` without a building, so conditional outputs keep
        their reasons, plus ``core_version``. Interfaces without Python read this
        file instead of copying names or labels.
    """
    if engine not in RELEASE_ENGINES:
        raise ValueError(f"Core publishes output capabilities for {RELEASE_ENGINES}, not {engine!r}")
    from ._version import __version__

    catalogue = output_capabilities()
    return dict(format=catalogue.pop("format"), core_version=__version__, **catalogue)


def release_asset_name(engine="energyplus"):
    """Return the release file name of ``release_output_capabilities(engine)``."""
    return f"output-capabilities-{engine}.json"
