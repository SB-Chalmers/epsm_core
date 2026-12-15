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
# Date modified: 2026-12-15
# Changelog:
#   2026-12-15 - Keep ten names at the top level; the rest are imported from their modules.
#   2026-10-20 - Export pure polygon scenes; move display lifecycle out of Core.
#   2026-10-03 - Add documented calendar, operational and archetype-application support.
#   2026-09-15 - Export the bundled Sveby residential standard API.
#   2026-09-11 - Export the typed HourlyOutputRequest API.
#   2026-09-06 - Document __init__ interfaces, examples, constraints and processing rationale.

"""Building specifications, operational standards and EnergyPlus simulation.

Notes
-----
The top level holds the names most work starts from: ``Building``, ``BuildingSnapshot``,
``Weather``, ``Footprint``, ``Readiness``, ``SimulationResult``, ``engine``, ``Engine``,
``available_engines`` and ``apply_delivery``. Everything else is imported from its
module: input records from ``epsm_core.specs``, renovation measures from
``epsm_core.renovation``, material quantities from ``epsm_core.inventory``, and so on.
Importing the package does not read a profile or weather and does not launch
EnergyPlus.

Examples
--------
Example::

    from epsm_core import Footprint
    from epsm_core.specs import GeometrySpec

    geometry = GeometrySpec.from_footprint(
        Footprint.rectangle(10, 8), storeys=2, storey_height_m=3
    )
    assert geometry.conditioned_floor_area_m2 == 160
"""

import logging as _stdlib_logging

from ._version import __version__ as __version__
from .building import Building, BuildingSnapshot, Readiness
from .delivery import apply_delivery
from .engines import Engine, available_engines, engine
from .results import SimulationResult
from .specs import Footprint
from .weather import Weather

__all__ = [
    "Building",
    "BuildingSnapshot",
    "Engine",
    "Footprint",
    "Readiness",
    "SimulationResult",
    "Weather",
    "apply_delivery",
    "available_engines",
    "engine",
]

# A library emits no output until its host selects handlers.
_stdlib_logging.getLogger("epsm_core").addHandler(_stdlib_logging.NullHandler())
