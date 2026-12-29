"""Geometric quantity drivers for renovation measures, derived from a Building.

Ventilation sizing (airflow, units, risers, terminals, ducts), PV array sizing
from roof area, and envelope target areas. Values are keyed by
``epsm_data.contract.QuantityDriver``; no price or factor is read here.
"""

from __future__ import annotations

import math
from dataclasses import replace

from epsm_data.contract import QuantityDriver as Q

#: Data's self-draught template: the residential minimum flow at a 2.5 m room height.
RESIDENTIAL_SELF_DRAUGHT_ACH = 0.5


def _polygon_area(points):
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1)
                   in zip(points, (*points[1:], points[0])))) / 2


def building_dimensions(building):
    """Return footprint area, storeys and height of each conditioned geometry part.

    A conditioned basement is served like a storey: it adds one storey of mains
    and extends the risers by the basement depth.
    """
    if building.geometry is None:
        raise ValueError("Ventilation quantities require building geometry")
    geometry = building.geometry
    basement = geometry.basement_depth_m if geometry.basement_conditioned else 0.0
    basement = basement or 0.0
    parts = []
    for part in building.geometry.parts:
        if not part.conditioned:
            continue
        footprint = part.footprint
        area = _polygon_area(footprint.exterior) - sum(_polygon_area(h) for h in footprint.holes)
        elevations = part.storey_elevations_m
        parts.append({"part_id": part.identifier, "footprint_m2": area,
                      "storeys": len(elevations) - 1 + (1 if basement else 0),
                      "height_m": elevations[-1] - elevations[0] + basement})
    if not parts:
        raise ValueError("Ventilation quantities require a conditioned geometry part")
    return parts


def ventilation_design(building, layout):
    """Return the layout and airflow inputs that suit this building's own ventilation.

    A new system moves the outdoor air the building already needs. The layout's flow is
    the residential minimum (0.35 l/(s m2), BBR 6:251), so a school or an office keeps
    its higher flow, and no building ends up below the minimum. Self-draught exchange
    above the residential 0.5 ACH is expressed per load-reference area and brings its
    timetable with it.

    Parameters
    ----------
    building : Building
        Building with an HVAC system and geometry, before the ventilation measure.
    layout : epsm_data.renovation.VentilationLayout
        Design assumptions of the measure.

    Returns
    -------
    tuple
        The layout with the design airflow, and airflow fields the new system takes over
        from a self-draught building.
    """
    airflow = building.hvac.airflow
    if airflow.topology != "S":
        flow = airflow.mechanical_vent_l_s_m2
    elif airflow.natural_exchange_ach <= RESIDENTIAL_SELF_DRAUGHT_ACH:
        return layout, {}
    else:
        area = _reference_area(building, building_dimensions(building))
        volume = building.geometry.conditioned_volume_m3
        # Rounded, so a flow of 3.0 survives the conversion to ACH and back.
        flow = round(airflow.natural_exchange_ach * volume / 3.6 / area, 6)
    if flow <= layout.mechanical_vent_l_s_m2:
        return layout, {}
    timetable = {} if airflow.topology != "S" else {
        "mechanical_vent_fraction": airflow.natural_exchange_fraction.model_dump(mode="json")}
    return replace(layout, mechanical_vent_l_s_m2=flow), timetable


def _reference_area(building, parts):
    return building.effective_load_reference_area_m2 or sum(
        p["footprint_m2"] * p["storeys"] for p in parts)


def ventilation_drivers(building, layout, existing):
    """Derive airflow, terminal, riser, unit and duct quantities from geometry.

    Risers serve ``riser_area_m2`` of footprint each and run the full part height;
    each new duct network adds risers plus horizontal mains per storey, and each
    new terminal adds one branch. Existing networks are retained, not replaced.
    """
    parts = building_dimensions(building)
    floor_area = _reference_area(building, parts)
    airflow = layout.mechanical_vent_l_s_m2 * floor_area
    systems = layout.new_duct_systems[existing]
    terminals = layout.new_terminals[existing]
    supply = math.ceil(floor_area / layout.supply_area_per_terminal_m2) if "supply" in terminals else 0
    exhaust = math.ceil(floor_area / layout.exhaust_area_per_terminal_m2) if "exhaust" in terminals else 0
    risers = sum(max(1, math.ceil(p["footprint_m2"] / layout.riser_area_m2)) for p in parts)
    network = sum(max(1, math.ceil(p["footprint_m2"] / layout.riser_area_m2)) * p["height_m"]
                  + p["storeys"] * p["footprint_m2"] * layout.main_duct_m_per_m2 for p in parts)
    return {Q.FLOOR_AREA_M2: floor_area, Q.AIRFLOW_L_S: airflow,
            Q.AHU_COUNT: float(math.ceil(airflow / layout.ahu_max_airflow_l_s)),
            Q.RISER_COUNT: float(risers * systems),
            Q.SUPPLY_TERMINAL_COUNT: float(supply), Q.EXHAUST_TERMINAL_COUNT: float(exhaust),
            Q.DUCT_LENGTH_M: systems * network + (supply + exhaust) * layout.branch_length_m}


def pv_drivers(building, layout):
    """Size a roof array: a share of the footprint on flat roofs, of the roof surface otherwise.

    Pitched parts use their actual outdoor ``ROOF`` element area; parts without
    such elements fall back to the footprint.
    """
    if building.geometry is None:
        raise ValueError("PV sizing requires building geometry")
    roofs = {}
    for element in building.elements:
        if element.role.value == "ROOF" and element.boundary == "Outdoors":
            roofs[element.part_id] = roofs.get(element.part_id, 0.0) + element.area_m2
    area = 0.0
    for part in building.geometry.parts:
        roof = part.roof or building.geometry.roof
        footprint = (_polygon_area(part.footprint.exterior)
                     - sum(_polygon_area(h) for h in part.footprint.holes))
        if roof is None or roof.shape == "flat":
            area += layout.flat_roof_share * footprint
        else:
            area += layout.pitched_roof_share * roofs.get(part.identifier, footprint)
    return {Q.PV_AREA_M2: area, Q.PV_CAPACITY_KWP: area * layout.module_w_m2 / 1000}


def envelope_drivers(elements, typical_window_area_m2=None):
    """Area drivers of targeted envelope elements; windows also get a unit count."""
    area = sum(e.area_m2 for e in elements)
    if typical_window_area_m2 is not None:
        return {Q.WINDOW_AREA_M2: area, Q.WINDOW_COUNT: area / typical_window_area_m2}
    return {Q.ELEMENT_AREA_M2: area}


#: Share of the indoor-outdoor difference across ground elements at design conditions.
GROUND_TEMPERATURE_FACTOR = 0.5
#: Volumetric heat capacity of air, J/(m3 K).
AIR_HEAT_CAPACITY_J_M3K = 1.2 * 1006


def heating_capacity_drivers(building, design_outdoor_temperature_c):
    """Size a replacement heat generator from the building's steady design heat load.

    The design load follows the structure of EN 12831-1:
    ``(H_T + H_V) * (theta_int - theta_e)``. ``H_T`` sums U times area over outdoor
    elements, ground elements at ``GROUND_TEMPERATURE_FACTOR``, and the declared
    thermal-bridge allowance. ``H_V`` takes mechanical outdoor air after sensible heat
    recovery, design infiltration and natural exchange. ``theta_int`` is the highest heating setpoint.

    Parameters
    ----------
    building : Building
        State before the measure, with constructions on every outdoor and ground
        element, an HVAC airflow and an operation profile.
    design_outdoor_temperature_c : float
        Design outdoor temperature in degrees Celsius (in Sweden, the DVUT of the site).

    Returns
    -------
    tuple of (dict, dict)
        ``{heating_capacity_kw: kW}`` and the effects behind it: conductances in W/K,
        temperatures in degrees Celsius and the design load in kW.

    Raises
    ------
    ValueError
        Missing constructions, airflow, operation or a design temperature at or above
        the indoor setpoint.
    """
    if not math.isfinite(design_outdoor_temperature_c):
        raise ValueError("design_outdoor_temperature_c must be finite")
    if building.hvac is None or building.operation is None or building.geometry is None:
        raise ValueError("Heat-pump sizing needs geometry, an HVAC system and an operation profile")
    outdoor = ground = envelope_area = 0.0
    for element in building.elements:
        if element.boundary not in ("Outdoors", "Ground"):
            continue
        if element.construction is None:
            raise ValueError("Heat-pump sizing needs a construction on every envelope element")
        conductance = element.construction.u_value * element.area_m2
        envelope_area += element.area_m2
        if element.boundary == "Outdoors":
            outdoor += conductance
        else:
            ground += conductance * GROUND_TEMPERATURE_FACTOR
    transmission = (outdoor + ground) * (1 + (building.thermal_bridge_uplift_fraction or 0.0))
    transmission += (building.thermal_bridge_delta_u_w_m2k or 0.0) * envelope_area
    airflow = building.hvac.airflow
    area = building.effective_load_reference_area_m2 or building.geometry.conditioned_floor_area_m2
    mechanical_m3_s = (airflow.mechanical_vent_l_s_m2 * area / 1000
                       * (1 - airflow.sensible_recovery_effectiveness))
    volume = building.geometry.conditioned_volume_m3
    infiltration_m3_s = airflow.infiltration_design_flow_m3_s(
        reference_area_m2=area, volume_m3=volume)
    natural_m3_s = airflow.natural_exchange_ach * volume / 3600
    ventilation = AIR_HEAT_CAPACITY_J_M3K * (mechanical_m3_s + infiltration_m3_s + natural_m3_s)
    indoor = max(building.operation.heating_setpoint.all_values)
    if design_outdoor_temperature_c >= indoor:
        raise ValueError("design_outdoor_temperature_c must be below the heating setpoint")
    load_kw = (transmission + ventilation) * (indoor - design_outdoor_temperature_c) / 1000
    effects = {"transmission_conductance_w_k": transmission,
               "ventilation_conductance_w_k": ventilation,
               "indoor_temperature_c": indoor,
               "design_outdoor_temperature_c": design_outdoor_temperature_c,
               "design_heat_load_kw": load_kw}
    return {Q("heating_capacity_kw"): load_kw}, effects
