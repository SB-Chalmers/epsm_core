"""Readiness parity between engines: what EnergyPlus runs, RC should run too.

Any building that is ready for EnergyPlus should be ready for every other
engine, apart from the documented :data:`READINESS_EXCEPTIONS`.
:func:`parity_buildings` is a small set of buildings that exercise the features
engines differ on, and :func:`readiness_gaps` lists what an engine refuses that
EnergyPlus accepts, each with the exception that explains it, if any.

Core's tests run the check against ``Building.readiness(engine="epsm_rc")``,
Core's own record of RC's limits. epsm_rc's tests run the same check against
the installed ``RCEngine``.

Examples
--------
>>> from epsm_core import engine
>>> from epsm_core.parity import readiness_gaps
>>> gaps = readiness_gaps(engine("energyplus"), engine("energyplus"))
>>> gaps
()
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["READINESS_EXCEPTIONS", "ReadinessException", "ReadinessGap", "parity_buildings",
           "readiness_gaps"]


@dataclass(frozen=True)
class ReadinessException:
    """A documented case that another engine refuses while EnergyPlus accepts it.

    Attributes
    ----------
    key : str
        Stable identifier.
    engine : str
        Engine name that refuses the case, such as ``"epsm_rc"``.
    message : str
        Text contained in the engine's readiness message for this case.
    reason : str
        Why the engine refuses it.
    status : str
        ``"permanent"`` (by design), ``"planned"`` (work is open to remove it) or
        ``"version"`` (a newer release of the engine removes it).
    issue : str
        Where the remaining work is tracked, or an empty string.
    """

    key: str
    engine: str
    message: str
    reason: str
    status: str
    issue: str = ""

    def explains(self, engine_name, message):
        """Whether this exception covers one readiness message of an engine."""
        return engine_name == self.engine and self.message in message


READINESS_EXCEPTIONS = (
    ReadinessException(
        "rc-5r1c-zones", "epsm_rc", "need thermal_model='iso52016_1'",
        "The legacy 5R1C model has one zone. Unconditioned basements, separately "
        "operated zones and unconditioned parts need the default ISO 52016-1 network.",
        "permanent"),
    ReadinessException(
        "rc-basement-outdoor-faces", "epsm_rc",
        "Unconditioned basements with faces to outdoor air are not supported",
        "RC's unconditioned basement zone has ground and house boundaries only; "
        "basement walls above grade are not modelled yet.",
        "planned", "epsm_rc (Phase 2)"),
    ReadinessException(
        "rc-iso13370-shared-basement", "epsm_rc", "iso13370_periodic_approximation",
        "The ISO 13370 periodic ground method needs one basement per building part. "
        "The default conductance multiplier runs these buildings.",
        "permanent", "epsm_rc#104"),
    ReadinessException(
        "rc-measured-windows-version", "epsm_rc", "epsm_rc does not read measured windows yet",
        "Measured windows run in epsm_rc 0.14.0 (dev, epsm_rc#142). Core keeps this "
        "message until that release; RC removes it itself.",
        "version"),
    ReadinessException(
        "rc-conditioned-attic-version", "epsm_rc",
        "epsm_rc does not model conditioned attics yet",
        "Conditioned attics run in epsm_rc 0.14.0 (dev, epsm_rc#154). Core keeps this "
        "message until that release; RC removes it itself.",
        "version"),
    ReadinessException(
        "rc-context-shading-version", "epsm_rc",
        "epsm_rc does not model explicit context shading",
        "Context shading needs epsm_rc 0.8.3 or later. Core reports it when no "
        "such release is installed.",
        "version"),
    ReadinessException(
        "rc-facade-shading-version", "epsm_rc",
        "epsm_rc does not model explicit facade shading geometry",
        "Overhangs need epsm_rc 0.12.1 or later, reveals and balconies 0.13.0. Core "
        "reports them when no such release is installed.",
        "version"),
    ReadinessException(
        "rc-unconditioned-parts-version", "epsm_rc",
        "epsm_rc requires conditioned above-grade parts",
        "Detached unconditioned parts run in epsm_rc 0.14.0 (dev). Core keeps this "
        "message until that release; RC removes it itself.",
        "version"),
    ReadinessException(
        "rc-unconditioned-basement-version", "epsm_rc",
        "epsm_rc cannot aggregate an unconditioned basement",
        "Unconditioned basements run as their own zone in epsm_rc 0.14.0 (dev). Core "
        "keeps this message until that release; RC removes it itself.",
        "version"),
)
"""Every documented case another engine refuses while EnergyPlus accepts it."""


@dataclass(frozen=True)
class ReadinessGap:
    """One readiness message an engine gives for a building EnergyPlus accepts.

    Attributes
    ----------
    case : str
        Name of the building in the checked set.
    message : str
        The engine's missing input or unsupported feature.
    exception : ReadinessException or None
        The documented exception that explains it, or None.
    """

    case: str
    message: str
    exception: ReadinessException | None


def parity_buildings():
    """Buildings that exercise the features engines differ on.

    Returns
    -------
    dict of str to Building
        Each building uses the illustrative reference preset with one feature
        added. All are ready for EnergyPlus.
    """
    from .building import Building
    from .specs import (
        BalconySpec,
        BuildingPart,
        ContextBuilding,
        ContextSpec,
        DeliverySpec,
        FacadeOverride,
        Footprint,
        FVPSpec,
        GeometrySpec,
        MeasuredWindow,
        OverhangSpec,
        PVSpec,
        RenewablesSpec,
        RoofSpec,
        ScheduleSpec,
        UnconditionedExchangeSpec,
        ZoneUseSpec,
        ZoningSpec,
    )

    def house(**geometry):
        options = dict(storeys=2, storey_height_m=3)
        options.update(geometry)
        return Building(preset="illustrative-reference", geometry=GeometrySpec.from_footprint(
            Footprint.rectangle(10, 8), **options))

    cases = {"reference": Building(preset="illustrative-reference")}

    building = Building(preset="illustrative-reference")
    building.context = ContextSpec(buildings=(ContextBuilding(
        identifier="neighbour", height_m=15,
        footprints=(Footprint(exterior=((-5, -20), (25, -20), (25, -10), (-5, -10))),)),))
    cases["context shading"] = building

    building = Building(preset="illustrative-reference")
    building.facade = building.facade.updated(overhang=OverhangSpec(depth_m=0.6))
    cases["overhangs"] = building

    building = Building(preset="illustrative-reference")
    building.facade = building.facade.updated(reveal_depth_m=0.2)
    cases["window reveals"] = building

    building = Building(preset="illustrative-reference")
    facade_id = building.elements[0].facade_id or next(
        e.facade_id for e in building.elements if e.facade_id)
    building.facade = building.facade.updated(
        balconies=(BalconySpec(facade_id=facade_id, width_m=2, depth_m=1),),
        overrides=(FacadeOverride(facade_id=facade_id, overhang=OverhangSpec(depth_m=1)),))
    cases["balcony and facade override"] = building

    building = Building(preset="illustrative-reference")
    building.facade = building.facade.updated(measured_windows=(
        MeasuredWindow.rectangle(facade_id, 0, start_m=1, sill_m=0.9, width_m=1.2,
                                 height_m=1.2),))
    cases["measured windows"] = building

    cases["conditioned basement"] = house(basement_depth_m=2.5, basement_conditioned=True)
    cases["unconditioned basement"] = house(basement_depth_m=2.5)
    building = house(basement_depth_m=2.5)
    building.unconditioned_exchange = (UnconditionedExchangeSpec(
        zone_kind="basement", outdoor_air_ach=0.5, source="parity check"),)
    cases["ventilated unconditioned basement"] = building

    cases["cold attic"] = house(roof=RoofSpec(shape="gable", pitch_deg=30))
    cases["conditioned attic"] = house(roof=RoofSpec(shape="gable", pitch_deg=30,
                                                     topology="conditioned_attic"))
    cases["perimeter and core zoning"] = house(zoning=ZoningSpec(mode="perimeter_core"))

    building = house()
    first = building.geometry.parts[0]
    building.geometry = building.geometry.updated(parts=(first, BuildingPart(
        identifier="garage", footprint=Footprint(exterior=((30, 0), (36, 0), (36, 6), (30, 6))),
        storey_elevations_m=(0.0, 3.0), conditioned=False)))
    cases["detached unconditioned part"] = building

    building = house()
    # Per-storey zoning names zones <part>_<part>_<storey>.
    building.zone_uses = (ZoneUseSpec(
        zone_name="main_main_0", use=building.operation.updated(
            heating_setpoint=ScheduleSpec.constant(18)), source="parity check"),)
    cases["separately operated zone"] = building

    building = Building(preset="illustrative-reference")
    hvac = building.hvac
    building.hvac = hvac.with_changes(
        airflow=hvac.airflow.updated(topology="F", sensible_recovery_effectiveness=0),
        delivery=DeliverySpec(fvp=FVPSpec(cop=3, capacity_kw=4)),
        renewables=RenewablesSpec(pv_systems=(PVSpec(dc_capacity_kw=5),)))
    cases["exhaust heat pump and PV"] = building
    return cases


def readiness_gaps(reference, other, buildings=None, *, weather=None,
                   exceptions=READINESS_EXCEPTIONS):
    """List what ``other`` refuses among the buildings ``reference`` accepts.

    Parameters
    ----------
    reference, other : Engine
        Engines with ``name`` and ``check()``; normally EnergyPlus and RC.
    buildings : dict of str to Building, optional
        Buildings to check. Default: :func:`parity_buildings`.
    weather : Weather or path-like, optional
        Weather passed to both checks.
    exceptions : sequence of ReadinessException
        The documented exceptions. Default: :data:`READINESS_EXCEPTIONS`.

    Returns
    -------
    tuple of ReadinessGap
        One row per readiness message of ``other`` for a building that
        ``reference`` accepts. A gap whose ``exception`` is None is undocumented.
    """
    buildings = parity_buildings() if buildings is None else buildings
    gaps = []
    for case, building in buildings.items():
        if not reference.check(building, weather=weather):
            continue
        readiness = other.check(building, weather=weather)
        for message in (*readiness.missing, *readiness.unsupported):
            explained = next((item for item in exceptions
                              if item.explains(other.name, message)), None)
            gaps.append(ReadinessGap(case, message, explained))
    return tuple(gaps)
