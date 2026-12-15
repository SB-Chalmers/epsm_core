# File: offsets.py
# Purpose: Inset footprints by facade and wall offsets while keeping facade identity.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-12-14
# Date modified: 2026-12-14
# Changelog:
#   2026-12-14 - Add facade and wall offsets as identity-preserving footprint insets.

"""Inset footprints by facade and wall offsets while keeping facade identity.

Notes
-----
``GeometrySpec.facade_offset_m`` says how far the outer face of the facade lies inside
the supplied outline (for example a roof-edge outline with eaves).
``GeometrySpec.wall_offset_m`` moves the thermal reference plane a further distance
inward from the outer face (for example half the wall thickness, to model at wall
centre lines). Both are applied as one inset of each exposed edge.

Each edge moves parallel to itself and neighbouring edges are re-intersected (a mitre
offset), so every ring keeps its vertex order and every facade keeps its ID. Edges that
touch another part of the same building, or carry a party wall, are not moved, so
internal contacts stay closed. An inset that would reverse or collapse an edge, make
the ring invalid, or needs to move two collinear neighbouring edges by different
distances is rejected with the part and facade named.

Shapely's ``buffer``/``offset_curve`` and straight-skeleton offsets handle collapsing
edges but renumber vertices; facade IDs and per-facade inputs depend on the numbering,
so this module uses the direct mitre construction instead.

Examples
--------
Example::

    from epsm_core import Footprint
    from epsm_core.specs import GeometrySpec

    geometry = GeometrySpec.from_footprint(
        Footprint.rectangle(10, 8), storeys=1, storey_height_m=3,
        facade_offset_m=0.5,
    )
    assert abs(geometry.footprints[0].area_m2 - 9 * 7) < 1e-9
"""

from __future__ import annotations

import math

from shapely.geometry import Polygon

PARALLEL_TOLERANCE = 1e-9
"""Sine of the angle below which two neighbouring edges count as collinear."""


def total_offset_m(geometry):
    """Return the combined inward offset in metres (facade plus wall).

    Parameters
    ----------
    geometry : GeometrySpec
        Geometry with ``facade_offset_m`` and ``wall_offset_m``.

    Returns
    -------
    float
        Sum of both offsets; zero means footprints are used unchanged.
    """
    return float(geometry.facade_offset_m) + float(geometry.wall_offset_m)


def fixed_edges(geometry, polygons):
    """Find the facade IDs that must not move: shared part contacts and party walls.

    Parameters
    ----------
    geometry : GeometrySpec
        Geometry whose parts and party walls are inspected.
    polygons : sequence of Polygon
        One polygon per part, in ``geometry.parts`` order and the same frame.

    Returns
    -------
    set of str
        Facade IDs kept in place.
    """
    from shapely.geometry import LineString

    from .geometry import facade_edges

    fixed = {wall.facade_id for wall in geometry.party_walls}
    for i, (part, polygon) in enumerate(zip(geometry.parts, polygons)):
        others = [p for j, p in enumerate(polygons) if j != i]
        for fid, a, b in facade_edges(polygon, part.identifier):
            edge = LineString([a, b])
            if any(edge.intersection(other.boundary).length > 1e-7 for other in others):
                fixed.add(fid)
    return fixed


def inset_polygon(polygon, distances, *, label="footprint"):
    """Move each edge inward by its own distance and re-intersect neighbouring edges.

    Parameters
    ----------
    polygon : Polygon
        Valid polygon; holes are courtyards.
    distances : Mapping[(int, int), float]
        Inward distance in metres per ``(ring index, edge index)``, as in facade IDs
        ``r<ring>.e<edge>``. Missing edges stay in place.
    label : str
        Part name used in error messages.

    Returns
    -------
    Polygon
        Same ring structure, vertex order and start points, moved inward.

    Raises
    ------
    ValueError
        The inset reverses or collapses an edge, makes the polygon invalid, or needs
        different distances on two collinear neighbouring edges.
    """
    rings = []
    for ri, ring in enumerate((polygon.exterior, *polygon.interiors)):
        coords = [tuple(c) for c in list(ring.coords)[:-1]]
        n = len(coords)
        # Inward means into the material: left of a counterclockwise exterior, right of a
        # clockwise one, and the opposite for courtyards.
        left = bool(ring.is_ccw) == (ri == 0)
        lines = []
        for ei in range(n):
            (ax, ay), (bx, by) = coords[ei], coords[(ei + 1) % n]
            length = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / length, (by - ay) / length
            nx, ny = (-uy, ux) if left else (uy, -ux)
            d = float(distances.get((ri, ei), 0.0))
            lines.append(((ax + nx * d, ay + ny * d), (ux, uy), d))
        moved = []
        for vi in range(n):
            (p, u, d0), (q, v, d1) = lines[vi - 1], lines[vi]
            cross = u[0] * v[1] - u[1] * v[0]
            if abs(cross) < PARALLEL_TOLERANCE:
                if abs(d0 - d1) > 1e-12:
                    raise ValueError(
                        f"{label}: collinear facades r{ri}.e{(vi - 1) % n} and r{ri}.e{vi} "
                        "would need different offsets; merge them or remove the offset")
                moved.append(q)
                continue
            # Intersect p + s*u with q + t*v.
            s = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / cross
            moved.append((p[0] + s * u[0], p[1] + s * u[1]))
        for ei in range(n):
            a, b = moved[ei], moved[(ei + 1) % n]
            old = lines[ei][1]
            if (b[0] - a[0]) * old[0] + (b[1] - a[1]) * old[1] <= 1e-6:
                raise ValueError(
                    f"{label}: offset collapses or reverses facade r{ri}.e{ei}; "
                    "use a smaller offset or simplify the outline")
        rings.append(moved)
    result = Polygon(rings[0], rings[1:])
    if not result.is_valid or result.area <= 1e-6:
        raise ValueError(f"{label}: offset makes the footprint invalid; use a smaller offset")
    return result


def inset_footprints(geometry, polygons):
    """Apply ``facade_offset_m + wall_offset_m`` to every part's exposed edges.

    Parameters
    ----------
    geometry : GeometrySpec
        Geometry supplying the offsets, parts and party walls.
    polygons : sequence of Polygon
        One polygon per part (source or prepared), same frame and order as the parts.

    Returns
    -------
    tuple
        Inset polygons and a report dict, or the unchanged polygons and ``None`` when
        both offsets are zero.

    Raises
    ------
    ValueError
        An inset is not possible; see :func:`inset_polygon`. Also raised when insetting
        opens a gap in a contact between parts.
    """
    offset = total_offset_m(geometry)
    if not offset:
        return tuple(polygons), None
    from .geometry import facade_edges

    fixed = fixed_edges(geometry, polygons)
    moved, parts = [], []
    for part, polygon in zip(geometry.parts, polygons):
        distances, kept = {}, []
        for fid, _, _ in facade_edges(polygon, part.identifier):
            ring, edge = (int(x[1:]) for x in fid.split(".")[-2:])
            if fid in fixed:
                kept.append(fid)
            else:
                distances[(ring, edge)] = offset
        result = inset_polygon(polygon, distances, label=f"Part {part.identifier!r}")
        moved.append(result)
        parts.append(dict(
            part_id=part.identifier,
            source_area_m2=polygon.area,
            inset_area_m2=result.area,
            fixed_facades=sorted(kept),
        ))
    for i, a in enumerate(polygons):
        for j in range(i + 1, len(polygons)):
            before = a.boundary.intersection(polygons[j].boundary).length
            after = moved[i].boundary.intersection(moved[j].boundary).length
            if moved[i].intersection(moved[j]).area > 1e-8 or (before > 1e-7 and after <= 1e-7):
                raise ValueError(
                    f"Offsets change the contact between parts {geometry.parts[i].identifier!r} "
                    f"and {geometry.parts[j].identifier!r}")
    report = dict(
        facade_offset_m=float(geometry.facade_offset_m),
        wall_offset_m=float(geometry.wall_offset_m),
        parts=parts,
    )
    return tuple(moved), report
