# File: model_size.py
# Purpose: Count the parts of a compiled epJSON model that drive EnergyPlus run cost.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-12-01
# Date modified: 2026-12-01
# Changelog:
#   2026-12-01 - Report model size so batch runners can schedule large models (#95).

"""Size of a compiled model, so batch runners can schedule large models separately."""

_SHADING_KINDS = ("Shading:Building:Detailed", "Shading:Site:Detailed", "Shading:Zone:Detailed")


def _plan_area(vertices):
    """Return the absolute plan (x-y) area of an epJSON vertex list in square metres."""
    points = [(v["vertex_x_coordinate"], v["vertex_y_coordinate"]) for v in vertices]
    return abs(
        sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))
    ) / 2


def model_size(model):
    """Count the objects in a compiled epJSON model that drive run time and memory.

    Parameters
    ----------
    model : dict
        Compiled epJSON model mapping object types to named objects.

    Returns
    -------
    dict
        ``zones``, ``heat_transfer_surfaces``, ``fenestration_surfaces``,
        ``shading_surfaces`` and ``shading_vertices`` counts, plus ``kiva_foundations``,
        ``kiva_floor_surfaces`` and ``kiva_floor_area_m2`` (zero without Kiva).

    Notes
    -----
    Shadow calculation cost grows with shading and exterior surfaces, heat balance cost with
    zones and surfaces, and Kiva cost with the area of ground-coupled floors.
    """

    surfaces = model.get("BuildingSurface:Detailed", {})
    shading = [o for kind in _SHADING_KINDS for o in model.get(kind, {}).values()]
    kiva_floors = [
        s for s in surfaces.values() if s.get("outside_boundary_condition") == "Foundation"
    ]
    return dict(
        zones=len(model.get("Zone", {})),
        heat_transfer_surfaces=len(surfaces),
        fenestration_surfaces=len(model.get("FenestrationSurface:Detailed", {})),
        shading_surfaces=len(shading),
        shading_vertices=sum(len(o.get("vertices", ())) for o in shading),
        kiva_foundations=len(model.get("Foundation:Kiva", {})),
        kiva_floor_surfaces=len(kiva_floors),
        kiva_floor_area_m2=round(sum(_plan_area(s.get("vertices", [])) for s in kiva_floors), 3),
    )
