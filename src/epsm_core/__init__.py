# File: __init__.py
# Purpose: Building specifications, bundled operational standards and EnergyPlus simulation.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-09-06 (documentation-header creation; not original file creation)
# Date modified: 2026-10-20
# Changelog:
#   2026-10-20 - Export pure polygon scenes; move display lifecycle out of Core.
#   2026-10-03 - Add documented calendar, operational and archetype-application support.
#   2026-09-15 - Export the bundled Sveby residential standard API.
#   2026-09-11 - Export the typed HourlyOutputRequest API.
#   2026-09-06 - Document __init__ interfaces, examples, constraints and processing rationale.

"""Building specifications, operational standards and EnergyPlus simulation.

Notes
-----
The package exposes explicit input specifications, a lazily loaded bundled Sveby
residential profile and compile/run helpers. Importing the package does not read the
profile or weather and does not launch EnergyPlus. Geometry inspection can operate
without thermal materials or engine installation.

Examples
--------
Example::

    from epsm_core import Footprint, GeometrySpec

    geometry = GeometrySpec.from_footprint(
        Footprint.rectangle(10, 8), storeys=2, storey_height_m=3
    )
    assert geometry.conditioned_floor_area_m2 == 160
"""

import logging as _stdlib_logging

from ._version import __version__ as __version__
from .builder import BuildingBuilder
from .building import (
    AuthoringLink,
    Building,
    BuildingElement,
    BuildingSnapshot,
    Equipment,
    HVACSystem,
    HVACTemplateResolution,
    InputAssignmentReport,
    OperationProfile,
    Readiness,
    RenovationStage,
)
from .building_adapter import run_building, thermal_construction
from .compiler import CompilationReport, EnergyPlusCompiler
from .constructions import solve_element_insulation
from .delivery import apply_delivery
from .dhw import DHWProfileSpec
from .district import DistrictPlan
from .engines import EnergyPlusEngine, Engine, available_engines, engine
from .gains import InternalGainSeries, resolve_internal_gains
from .generic_programme import GenericOtherProgramme
from .inventory import (
    EndOfLifeInventory,
    InPlaceQuantity,
    MaterialFlows,
    MaterialInventory,
    MaterialQuantity,
)
from .preflight import preflight_energyplus
from .preparation import GeometryPolicy, GeometryPreparationResult, prepare_geometry
from .profile_resolution import ResolvedOperatingProfile, resolve_operating_profile
from .pv import run_pvwatts
from .quantities import quantity_takeoff
from .renovation import (
    AddInsulation,
    ChangeAirflow,
    InstallFVP,
    InstallPV,
    ReplaceGlazing,
    apply_renovation,
)
from .resolved import ResolvedBuildingInput, resolve_building
from .results import SimulationResult
from .runner import EnergyPlusRunner, SimulationError
from .self_draught import natural_exchange_for_total, with_self_draught_total
from .specs import (
    AirflowSpec,
    ApartmentLayoutSpec,
    ApartmentType,
    AssessmentReference,
    BalconySpec,
    BuildingPart,
    BuildingSpec,
    ClimateSpec,
    ConstructionSpec,
    ContextBuilding,
    ContextSpec,
    DatasetReference,
    DeliverySpec,
    EnvelopeSpec,
    FacadeOverride,
    FacadeSpec,
    Footprint,
    FootprintCleanupSpec,
    FoundationSpec,
    FVPSpec,
    GainPartitionSpec,
    GeometrySpec,
    GlazingSpec,
    GroundTemperatureSpec,
    HeatingDeliverySpec,
    LayerSpec,
    MaterialSpec,
    MeasuredWindow,
    OverhangSpec,
    PartyWall,
    PartyWallNeighbor,
    PhysicalQuantity,
    ProvenanceSpec,
    PVSpec,
    QuantityChange,
    RenewablesSpec,
    RenovationRecord,
    RoofSpec,
    SchedulePeriod,
    ScheduleSpec,
    SourceRecord,
    UnconditionedExchangeSpec,
    UseSpec,
    WindowLayoutSpec,
    WindowPattern,
    ZoneUseSpec,
    ZoningSpec,
)
from .standards import SvebyResidentialSpec
from .weather import Weather, climate_from_epw

__all__ = [
    "AuthoringLink", "Building", "BuildingElement", "BuildingSnapshot", "HVACSystem", "OperationProfile",
    "Readiness", "InputAssignmentReport", "HVACTemplateResolution",
    "ResolvedOperatingProfile", "resolve_operating_profile",
    "natural_exchange_for_total", "with_self_draught_total",
    "ResolvedBuildingInput",
    "resolve_building", "RenovationStage", "MaterialFlows", "MaterialInventory", "MaterialQuantity",
    "EndOfLifeInventory", "InPlaceQuantity",
    "Weather",
    "Equipment",
    "run_building", "thermal_construction", "preflight_energyplus",
    "Engine", "EnergyPlusEngine", "engine", "available_engines",
    "solve_element_insulation",
    "DHWProfileSpec",
    "GenericOtherProgramme",
    "SvebyNonResidentialSpec",
    "FootprintCleanupSpec",
    "synthetic_context",
    "scene_data",
    "scene_schema",
    "geometry_scene_data",
    "CompilerSettings",
    "output_capabilities",
    "delivery_output_capabilities",
    "output_label",
    "release_output_capabilities",
    "HourlyOutputRequest",
    "RoofSpec",
    "WindowLayoutSpec",
    "WindowPattern",
    "OverhangSpec",
    "BalconySpec",
    "MeasuredWindow",
    "ApartmentType",
    "ApartmentLayoutSpec",
    "GeometryPolicy",
    "GeometryPreparationResult",
    "prepare_geometry",
    "quantity_takeoff",
    "BuildingBuilder",
    "SvebyResidentialSpec",
    "CompilationReport",
    "EnergyPlusCompiler",
    "EnergyPlusRunner",
    "SimulationError",
    "SimulationResult",
    "DistrictPlan",
    "AirflowSpec",
    "AssessmentReference",
    "DatasetReference",
    "PhysicalQuantity",
    "QuantityChange",
    "RenovationRecord",
    "BuildingSpec",
    "BuildingPart",
    "PartyWall",
    "PartyWallNeighbor",
    "ClimateSpec",
    "ConstructionSpec",
    "ContextBuilding",
    "ContextSpec",
    "DeliverySpec",
    "HeatingDeliverySpec",
    "EnvelopeSpec",
    "FacadeOverride",
    "FacadeSpec",
    "Footprint",
    "FVPSpec",
    "GeometrySpec",
    "ZoningSpec",
    "GlazingSpec",
    "FoundationSpec",
    "GainPartitionSpec",
    "InternalGainSeries",
    "resolve_internal_gains",
    "GroundTemperatureSpec",
    "LayerSpec",
    "MaterialSpec",
    "ProvenanceSpec",
    "PVSpec",
    "RenewablesSpec",
    "ScheduleSpec",
    "SchedulePeriod",
    "SourceRecord",
    "UseSpec",
    "ProgramBlend",
    "ProgramComponent",
    "ZoneUseSpec",
    "UnconditionedExchangeSpec",
    "climate_from_epw",
    "AddInsulation",
    "ChangeAirflow",
    "InstallFVP",
    "InstallPV",
    "ReplaceGlazing",
    "apply_renovation",
    "run_pvwatts",
    "apply_delivery",
]

# A library emits no output until its host selects handlers.

from .context import synthetic_context
from .inspection import geometry_scene_data
from .nonresidential import SvebyNonResidentialSpec
from .outputs import (
    delivery_output_capabilities,
    output_capabilities,
    output_label,
    release_output_capabilities,
)

# Explicit area-weighted mixed-use operation (no implicit spatial allocation).
from .programs import ProgramBlend as ProgramBlend
from .programs import ProgramComponent as ProgramComponent
from .scene import scene_data, scene_schema
from .settings import CompilerSettings, HourlyOutputRequest

_stdlib_logging.getLogger("epsm_core").addHandler(_stdlib_logging.NullHandler())
