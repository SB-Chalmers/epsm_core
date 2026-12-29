"""Apply epsm_data renovation candidates with quantities taken from building geometry.

Data defines what a candidate installs as a typed payload; this module resolves
each payload type with one registered resolver, which chooses physical targets
and derives quantity drivers. The result is a ``ResolvedMeasure`` handed to
:meth:`Building.renovate`, the single renovation path. No price or climate factor
is read here.

Examples
--------
>>> from epsm_data import Catalogue, RenovationCatalogue
>>> from epsm_core import Building
>>> from epsm_core.measures import apply_candidates
>>> library = Catalogue.load()
>>> renovations = RenovationCatalogue.load(library)
>>> building = Building(preset="illustrative-reference",
...     construction_set=library.get("mf_se03", state="existing").construction_set)
>>> wall = renovations.filter("insulate_wall")[0]
>>> renovated = apply_candidates(building, wall)
>>> renovated.stages[0].quantities[0].measure_type
'insulate_wall'
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, replace

from epsm_data.contract import BOVERKET_REF, CARBON_REFERENCE, CARBON_REFERENCE_ID
from epsm_data.contract import QuantityDriver as Q
from epsm_data.domain.enums import BuildingElement as Role
from epsm_data.renovation import (
    Airtightness,
    DHWReduction,
    LayerAddition,
    PVArray,
    SystemSwap,
    WindowSwap,
)

from .building import Building, Installation, MeasureQuantities, _validated_installations
from .renovation_apply import ResolvedMeasure
from .takeoff import (
    building_dimensions,
    envelope_drivers,
    heating_capacity_drivers,
    pv_drivers,
    ventilation_design,
    ventilation_drivers,
)

try:  # epsm_data releases before the heat-pump measure have no HeatingSwap.
    from epsm_data.renovation.candidates import HeatingSwap
except ImportError:  # pragma: no cover - exercised only against older Data
    HeatingSwap = None

__all__ = ["RESOLVERS", "Resolution", "apply_candidates", "building_dimensions",
           "existing_equipment", "with_existing_equipment",
           "pv_drivers", "resolve_candidate", "resolve_sealing", "ventilation_drivers"]

logger = logging.getLogger(__name__)

#: Installation families a new heat generator takes out of the building.
HEAT_GENERATOR_FAMILIES = ("heat_generator", "heat_pump")
#: Installation families a new ventilation system takes out of the building.
VENTILATION_FAMILIES = ("fan", "ahu")
#: Existing ventilation unit by airflow topology; natural ventilation has none.
EXISTING_VENTILATION_UNITS = {"F": "fan.exhaust_300", "FT": "ahu.ftx_300", "FTX": "ahu.ftx_300"}


@dataclass(frozen=True)
class Resolution:
    """What a payload resolver found: operations, targets and quantity drivers."""

    operations: tuple
    targets: tuple[str, ...]
    drivers: dict
    effects: dict | None = None
    replaces: tuple[str, ...] = ()


def _no_selectors(element_ids, candidate):
    if element_ids:
        raise ValueError(f"{candidate.candidate_id} does not target envelope elements")


def _envelope_targets(building, candidate, element_ids, role=None):
    """Targets of an envelope payload: selected elements, or its default boundaries."""
    payload = candidate.payload
    role = role or candidate.role
    selected = set(element_ids or ())
    # By default only the thermal envelope is renovated: shared party walls and
    # internal floors keep their construction. A layer addition may name other
    # boundaries, such as the ceiling over an unheated basement.
    boundaries = set(getattr(payload, "target_boundaries", ()) or ("Outdoors", "Ground"))
    if ("Internal" in boundaries and candidate.role.value == "GROUND_FLOOR"
            and (building.geometry is None or not building.geometry.basement_depth_m
                 or building.geometry.basement_conditioned)):
        raise ValueError(f"{candidate.candidate_id} needs an unheated basement below the ground floor")
    elements = [e for e in building.elements if e.role == role
                and (e.identifier in selected if selected else e.boundary in boundaries)]
    if selected - {e.identifier for e in elements}:
        raise ValueError(f"Selected elements are not {role.value} elements")
    if not elements:
        raise ValueError(f"The building has no {role.value} elements")
    if any(e.construction is None for e in elements):
        raise ValueError("Every target needs an assigned construction")
    if len({_construction_key(e.construction) for e in elements}) != 1:
        raise ValueError("Targets have different constructions; renovate them as separate selections")
    return elements


def _roof_topologies(building):
    """Roof topologies of the building's parts; empty when it has no geometry."""
    geometry = building.geometry
    if geometry is None:
        return set()
    return {(part.roof or geometry.roof).topology for part in geometry.parts}


def _compact_roof_role(building, candidate):
    """``TOP_FLOOR`` when a compact-roof ``ROOF`` addition must act on the top boundary.

    A compact roof is one physical boundary, released as ``TOP_FLOOR`` (see
    :func:`epsm_core.physical_geometry.construction_source_role`). A layer addition
    authored for the ``ROOF`` of compact roofs therefore renovates the top boundary
    of every compact part. Cold-attic weather shells keep their own ``ROOF`` role.
    """
    if (candidate.role == Role.ROOF and "compact" in candidate.payload.roof_topologies
            and "compact" in _roof_topologies(building)):
        return Role.TOP_FLOOR
    return None


def _compact_roof_elements(building, elements):
    geometry = building.geometry
    compact = {part.identifier for part in geometry.parts
               if (part.roof or geometry.roof).topology == "compact"}
    return [e for e in elements if e.part_id in compact]


def _as_role(operation, role):
    """The same construction operation, with its incoming component applied to ``role``."""
    component = operation.component
    return replace(operation, role=role,
                   component=component.with_changes(application=role) if component else None)


def resolve_layers(building, candidate, element_ids, *, roof_topology=None, **_):
    payload = candidate.payload
    if payload.roof_topologies:
        topologies = {roof_topology} if roof_topology is not None else _roof_topologies(building)
        if topologies and not topologies & set(payload.roof_topologies):
            raise ValueError(f"{candidate.candidate_id} applies to {payload.roof_topologies} roofs")
    role = _compact_roof_role(building, candidate)
    if role is None:
        elements = _envelope_targets(building, candidate, element_ids)
        operations = payload.operations_for(elements[0].construction)
    else:
        elements = _envelope_targets(building, candidate, element_ids, role)
        if not element_ids:
            elements = _compact_roof_elements(building, elements)
            if not elements:
                raise ValueError("The building has no compact roof")
        operations = tuple(_as_role(op, role)
                           for op in payload.operations_for(elements[0].construction))
    return Resolution(operations, tuple(e.identifier for e in elements),
                      envelope_drivers(elements))


def resolve_window(building, candidate, element_ids, **_):
    elements = _envelope_targets(building, candidate, element_ids)
    return Resolution(candidate.payload.operations_for(elements[0].construction),
                      tuple(e.identifier for e in elements),
                      envelope_drivers(elements, candidate.payload.typical_window_area_m2))


def resolve_system(building, candidate, element_ids, **_):
    _no_selectors(element_ids, candidate)
    payload = candidate.payload
    if building.hvac is None:
        raise ValueError("Ventilation renovation requires an existing HVAC system")
    existing = building.hvac.airflow.topology
    if payload.from_ventilation and existing not in payload.from_ventilation:
        raise ValueError(f"{candidate.candidate_id} cannot replace {existing} ventilation")
    layout, timetable = ventilation_design(building, payload.layout)
    payload = replace(payload, layout=layout, airflow={**payload.airflow, **timetable})
    return Resolution((payload.operation(candidate.candidate_id, candidate.source_references),),
                      (), ventilation_drivers(building, payload.layout, existing),
                      replaces=VENTILATION_FAMILIES)


def resolve_heating(building, candidate, element_ids, *, design_outdoor_temperature_c=None,
                    **_):
    """Replace the space-heat generator, sized from the design heat load."""
    _no_selectors(element_ids, candidate)
    payload = candidate.payload
    delivery = None if building.hvac is None else building.hvac.delivery
    if delivery is None or (delivery.heating is None and delivery.fvp is None):
        raise ValueError(f"{candidate.candidate_id} replaces an existing heat source; "
                         "the building declares no heating delivery")
    if delivery.fvp is not None:
        raise ValueError(f"{candidate.candidate_id} cannot replace an exhaust-air heat pump (FVP); "
                         "its heat comes from the ventilation exhaust")
    carrier = delivery.heating.carrier
    if payload.from_heating and carrier not in payload.from_heating:
        raise ValueError(f"{candidate.candidate_id} cannot replace {carrier} heating; "
                         f"it replaces {', '.join(payload.from_heating)}")
    if design_outdoor_temperature_c is None:
        raise ValueError(f"{candidate.candidate_id} is sized from the design heat load: pass "
                         "design_outdoor_temperature_c (the site's DVUT in degrees Celsius)")
    drivers, effects = heating_capacity_drivers(building, design_outdoor_temperature_c)
    return Resolution((payload.operation(candidate.source_references),), (), drivers, effects,
                      replaces=HEAT_GENERATOR_FAMILIES)


def resolve_pv(building, candidate, element_ids, **_):
    _no_selectors(element_ids, candidate)
    drivers = pv_drivers(building, candidate.payload)
    return Resolution((candidate.payload.operation(drivers[Q.PV_CAPACITY_KWP]),), (), drivers)


def resolve_dhw(building, candidate, element_ids, **_):
    _no_selectors(element_ids, candidate)
    if building.effective_load_reference_area_m2 is None:
        raise ValueError("DHW measures need a load reference floor area")
    return Resolution((candidate.payload.operation(),), (), {})


def resolve_airtightness(building, candidate, element_ids, *, hosts=(), **_):
    """Scale the nominal reduction by the outdoor envelope share its hosts renovated."""
    _no_selectors(element_ids, candidate)
    if not hosts:
        raise ValueError(f"{candidate.candidate_id} cannot be applied by itself; apply one of "
                         f"{', '.join(candidate.kind.hosts)} in the same stage")
    areas = {e.identifier: e.area_m2 for e in building.elements if e.boundary == "Outdoors"}
    renovated = sum(areas.get(i, 0.0) for host in hosts for i in host.target_element_ids)
    envelope = sum(areas.values())
    if renovated <= 0 or envelope <= 0:
        raise ValueError(f"{candidate.candidate_id} needs host measures on the outdoor envelope")
    share = min(renovated / envelope, 1.0)
    operation = candidate.payload.operation(share)
    logger.warning(
        "Default airtightness assumption applied: %s reduces infiltration by %.1f %% "
        "(nominal %.0f %% x renovated envelope share %.2f)",
        candidate.candidate_id, 100 * operation.fraction,
        100 * candidate.payload.nominal_reduction, share,
        extra={"epsm_event": "renovation.sealing.default_applied",
               "epsm_context": {"building_id": building.identifier},
               "epsm_details": {"candidate_id": candidate.candidate_id,
                                "host_measure_ids": [h.measure_id for h in hosts],
                                "nominal_reduction": candidate.payload.nominal_reduction,
                                "envelope_share": share, "reduction": operation.fraction}})
    return Resolution((operation,), (), {}, {
        "renovated_envelope_area_m2": renovated, "envelope_share": share,
        "infiltration_reduction": operation.fraction})


RESOLVERS = {
    LayerAddition: resolve_layers,
    WindowSwap: resolve_window,
    SystemSwap: resolve_system,
    PVArray: resolve_pv,
    DHWReduction: resolve_dhw,
    Airtightness: resolve_airtightness,
}
if HeatingSwap is not None:
    RESOLVERS[HeatingSwap] = resolve_heating


def resolve_candidate(building, candidate, *, element_ids=None, measure_id=None,
                      roof_topology=None, hosts=(), design_outdoor_temperature_c=None):
    """Resolve one candidate into a measure ``Building.renovate`` applies.

    Parameters
    ----------
    building : Building
        State before the measure; quantities come from its geometry and elements.
    candidate : epsm_data.renovation.RenovationCandidate
        A candidate loaded with :meth:`RenovationCatalogue.load`.
    element_ids : sequence of str, optional
        Physical elements to renovate; the payload's default targets otherwise.
    measure_id : str, optional
        Identity in the renovation stage; the candidate ID by default.
    roof_topology : str, optional
        Checked against layer additions restricted to a roof topology.
    hosts : sequence of ResolvedMeasure, optional
        Host measures in the same stage; only dependent candidates use them.
    design_outdoor_temperature_c : float, optional
        Design outdoor temperature (the site's DVUT) in degrees Celsius. Required by
        heat-pump measures, which size the unit from the design heat load.
    """
    if not isinstance(building, Building):
        raise TypeError("building must be an epsm_core Building")
    if not candidate.kind.standalone and not hosts:
        raise ValueError(f"{candidate.candidate_id} cannot be applied by itself; apply one of "
                         f"{', '.join(candidate.kind.hosts)} with apply_candidates")
    resolver = RESOLVERS.get(type(candidate.payload))
    if resolver is None:
        raise TypeError(f"No resolver for {type(candidate.payload).__name__}")
    found = resolver(building, candidate, element_ids, roof_topology=roof_topology, hosts=hosts,
                     design_outdoor_temperature_c=design_outdoor_temperature_c)
    drivers = {Q.BUILDING: 1.0, **found.drivers}
    if building.effective_load_reference_area_m2 is not None:
        drivers.setdefault(Q.FLOOR_AREA_M2, building.effective_load_reference_area_m2)
    measure_id = measure_id or candidate.candidate_id
    installations = [item for item in (
        _installation(product, drivers, measure_id, found.targets, candidate.candidate_id)
        for product in candidate.products) if item is not None]
    return ResolvedMeasure(
        measure_id, found.operations, found.targets, tuple(installations),
        MeasureQuantities(measure_id, candidate.candidate_id, candidate.measure_type, drivers,
                          found.effects or {}),
        getattr(candidate.payload, "retains_existing", False),
        requires_measure_ids=tuple(h.measure_id for h in hosts),
        replaces_installations=found.replaces)


def _installation(product, drivers, prefix, targets=(), candidate_id=None):
    """One installed product sized from the drivers, or None when its amount is zero."""
    amount = drivers.get(product.driver, 0.0) * product.quantity_per_driver
    if amount <= 0:
        return None
    refs = [(BOVERKET_REF, product.boverket_id)] if product.boverket_id else []
    reference = product.carbon_reference
    if reference is not None:
        # The full record travels with the occurrence, as for windows in inventory.
        refs += [(CARBON_REFERENCE_ID, reference.identifier),
                 (CARBON_REFERENCE, json.dumps(reference.to_dict(), sort_keys=True,
                                               separators=(",", ":")))]
    return Installation(
        f"{prefix}.{product.product_id}", product.product_id, product.description,
        product.unit, amount,
        amount * product.mass_kg_per_unit if product.mass_kg_per_unit is not None else None,
        tuple(refs), tuple(targets), candidate_id)


def resolve_sealing(building, candidate, hosts):
    """Resolve a dependent candidate for the envelope its host measures renovate."""
    return resolve_candidate(building, candidate, hosts=tuple(hosts))


def apply_candidates(building, *selections, companions=True, design_outdoor_temperature_c=None,
                     year=None):
    """Apply candidates as one renovation stage and return the renovated child.

    Each selection is a candidate or ``(candidate, element_ids)``. Two selections
    must not renovate the same element. Dependent companions of the selected
    candidates, such as sealing after window replacement, are added after their
    hosts unless ``companions`` is False; a dependent candidate can also be
    selected explicitly but never without a host in the same stage.
    ``design_outdoor_temperature_c`` (the site's DVUT) sizes heat-pump measures.
    ``year`` is the calendar year of the stage, passed to ``Building.renovate``.
    """
    measures, claimed, dependents, hosted = [], set(), {}, {}
    for selection in selections:
        candidate, element_ids = selection if isinstance(selection, tuple) else (selection, None)
        if not candidate.kind.standalone:
            if element_ids:
                raise ValueError(f"{candidate.candidate_id} does not accept element selectors")
            dependents[candidate.candidate_id] = candidate
            continue
        measure = resolve_candidate(building, candidate, element_ids=element_ids,
                                    design_outdoor_temperature_c=design_outdoor_temperature_c)
        kind = candidate.measure_type
        overlap = claimed.intersection(measure.target_element_ids)
        if overlap or (not measure.target_element_ids
                       and any(m.quantities.measure_type == kind for m in measures)):
            raise ValueError(f"{measure.measure_id} renovates elements already in this stage")
        claimed.update(measure.target_element_ids)
        measures.append(measure)
        for companion in candidate.companion_candidates if companions else ():
            dependents.setdefault(companion.candidate_id, companion)
            hosted.setdefault(companion.candidate_id, []).append(measure)
    for candidate_id, candidate in dependents.items():
        hosts = hosted.get(candidate_id) or [
            m for m in measures if m.quantities.measure_type in candidate.kind.hosts]
        measures.append(resolve_sealing(building, candidate, hosts))
    return building.renovate(*measures, year=year)


def _construction_key(construction):
    from epsm_data.catalogue.serialization import element_to_dict

    return repr(element_to_dict(construction))


def existing_equipment(building, renovations, *, design_outdoor_temperature_c=None, fuel=None):
    """Installations for the heat generator and ventilation unit a building already has.

    The heat generator comes from the heating carrier through
    ``renovations.existing_heat_generator(carrier, fuel=)`` and is sized in kW from the
    design heat load, as a replacement heat pump is. The ventilation unit follows the
    airflow topology (an exhaust fan for F, an air handling unit for FT and FTX) and is
    counted per unit of the catalogue's ventilation layout. Heat generators come from
    ``renovations.existing_equipment()`` and ventilation units from the catalogue's own
    products, so each row carries Data's factor references.

    Parameters
    ----------
    building : Building
        The building as found, before any renovation stage.
    renovations : epsm_data.RenovationCatalogue
        Catalogue that defines the existing-equipment products.
    design_outdoor_temperature_c : float, optional
        Design outdoor temperature (the site's DVUT) in degrees Celsius. Without it the
        heat generator is left out, because its size would be a guess.
    fuel : str, optional
        Fuel of a ``fuel`` boiler (``oil``, ``gas`` or ``biomass``); Data's default
        otherwise.

    Returns
    -------
    tuple of (tuple of Installation, tuple of str)
        The installations and a note for each piece of equipment left out.
    """
    # Ventilation units are the catalogue's own products, so one factor serves the
    # existing unit and its replacement.
    products = {p.product_id: p for c in renovations for p in c.products}
    products.update(renovations.existing_equipment())
    installations, notes = [], []
    hvac = building.hvac
    heating = None if hvac is None or hvac.delivery is None else hvac.delivery.heating
    if heating is None or hvac.delivery.fvp is not None:
        notes.append("No heat generator recorded: the building declares no separate "
                     "heating delivery")
    elif design_outdoor_temperature_c is None:
        notes.append("No heat generator recorded: pass design_outdoor_temperature_c (the "
                     "site's DVUT) to size it from the design heat load")
    else:
        try:
            product_id = renovations.existing_heat_generator(heating.carrier, fuel=fuel)
        except ValueError as error:
            product_id = None
            notes.append(f"No heat generator recorded: {error}")
        if product_id is not None:
            drivers, _ = heating_capacity_drivers(building, design_outdoor_temperature_c)
            item = _installation(products[product_id], drivers, "existing")
            if item is not None:
                installations.append(item)
    topology = None if hvac is None else hvac.airflow.topology
    unit = EXISTING_VENTILATION_UNITS.get(topology)
    if unit is not None:
        layouts = [c.payload.layout for c in renovations
                   if isinstance(c.payload, SystemSwap) and c.payload.layout is not None]
        if not layouts:
            notes.append("No ventilation unit recorded: the catalogue has no ventilation layout")
        else:
            floor_area = building.effective_load_reference_area_m2 or sum(
                p["footprint_m2"] * p["storeys"] for p in building_dimensions(building))
            airflow = (hvac.airflow.mechanical_vent_l_s_m2 or 0.0) * floor_area
            drivers = {Q.AIRFLOW_L_S: airflow, Q.AHU_COUNT: float(
                max(1, math.ceil(airflow / layouts[0].ahu_max_airflow_l_s)))}
            item = _installation(products[unit], drivers, "existing")
            if item is not None:
                installations.append(item)
    return tuple(installations), tuple(notes)


def with_existing_equipment(building, renovations, *, design_outdoor_temperature_c=None,
                            fuel=None):
    """A copy of an unrenovated building with its existing equipment installed.

    See :func:`existing_equipment`. Each piece left out is logged with the reason.
    A heat-pump measure later removes the heat generator, and a ventilation measure the
    fan or air handling unit, so a renovation stage records what it takes out.

    Raises
    ------
    ValueError
        The building already has renovation stages, or already has equipment of these
        families.
    """
    if building.stages:
        raise ValueError("Existing equipment belongs to the building as found, before any stage")
    families = set(HEAT_GENERATOR_FAMILIES) | set(VENTILATION_FAMILIES)
    if any(item.family in families for item in building.installations):
        raise ValueError("The building already records a heat generator or ventilation unit")
    installations, notes = existing_equipment(
        building, renovations, design_outdoor_temperature_c=design_outdoor_temperature_c,
        fuel=fuel)
    for note in notes:
        logger.warning(note, extra={"epsm_event": "existing_equipment.left_out"})
    child = building.copy()
    child._installations = _validated_installations((*building.installations, *installations))
    return child
