# File: roofs.py
# Purpose: Validated pitched attic shells; skeleton failures never become flat roofs.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-09-06 (documentation-header creation; not original file creation)
# Date modified: 2026-12-01
# Changelog:
#   2026-12-01 - Lift eave nodes of attic walls below 0.002 m2 so EnergyPlus accepts them (#92).
#   2026-10-05 - Preserve convex gable walls as single faces to avoid short floor T junctions.
#   2026-10-05 - Reject zero-clearance roof facets before creating duplicate boundaries.
#   2026-10-03 - Preserve strict generated-edge checks and pooled vertex identity.
#   2026-09-11 - Generate pitched roof shells using shared vertices and open backend rings.
#   2026-09-06 - Document roofs interfaces, examples, constraints and processing rationale.

"""Validated pitched attic shells; skeleton failures never become flat roofs.

Notes
-----
Pitched roofs use plane-based gable/mono-pitch geometry or the optional straight-
skeleton backend for hips. Projected coverage, orientation and overlap checks prevent
silent loss of courtyards or roof area. Failed generation is never replaced by a flat
roof here.

Examples
--------
Example::

    from epsm_core.roofs import roof_faces

    from shapely.geometry import box
    from epsm_core.specs import RoofSpec

    faces = roof_faces(box(0, 0, 20, 10), RoofSpec(shape="gable"), 6)
"""

import math
from importlib.metadata import PackageNotFoundError, version

import numpy as np
from shapely import constrained_delaunay_triangles, unary_union
from shapely.geometry import LineString, Polygon
from shapely.ops import split

from .geometry import facade_edges
from .surface_checks import (
    ENGINE_ENCLOSURE_TOLERANCE_M,
    MIN_EDGE_M,
    MIN_GENERATED_EDGE_M,
    properties,
)


def _unsplit_convex_attic_wall(candidates, base):
    """Represent a two-slope gable edge as one exact convex wall when possible.

    Parameters
    ----------
    candidates : list[tuple[float, float, float, float]]
        Boundary nodes sorted by distance along one source facade: distance, x, y, z.
    base : float
        Attic floor elevation in metres.

    Returns
    -------
    list[list[float]] or None
        One convex triangle/quad/pentagon, or None to retain segment emission.

    Notes
    -----
    A ridge close to a facade endpoint used to create two walls and a short
    floor-edge T junction. Core's exact edge noding proves closure, but EnergyPlus
    24.2 isEnclosedVolume inserts missing collinear points with 1 cm tolerances.
    That can misidentify the short split near other footprint vertices. Keeping
    the complete convex wall removes that artificial floor split without moving
    any roof node or changing area, volume, facade identity or constructions.
    Only one interior roof node is eligible. Concave profiles, redundant vertices
    and engine-collinear turns retain the original segmented representation.
    """
    if len(candidates) != 3:
        return None
    first, last = candidates[0], candidates[-1]
    points = [[first[1], first[2], base], [last[1], last[2], base]]
    points.extend([x, y, z] for _, x, y, z in reversed(candidates))
    points = [p for i, p in enumerate(points) if math.dist(p, points[i - 1]) > 1e-8]
    try:
        _, _, drop = properties(points)
    except ValueError:
        return None
    projected = np.delete(np.asarray(points), drop, axis=1)
    polygon = Polygon(projected)
    if not polygon.equals(polygon.convex_hull):
        return None
    edges = np.roll(projected, -1, axis=0) - projected
    previous = np.roll(edges, 1, axis=0)
    turn = np.abs(edges[:, 0] * previous[:, 1] - edges[:, 1] * previous[:, 0])
    turn /= np.linalg.norm(edges, axis=1) * np.linalg.norm(previous, axis=1)
    if np.any(turn <= 1.000001e-6):
        return None
    return points


# EnergyPlus 24.2 warns "Very small surface area" below 0.001 m2 and acceptance rejects
# the run. Generated attic walls keep a twofold margin.
ENERGYPLUS_SMALL_SURFACE_AREA_M2 = 0.001
MIN_ATTIC_WALL_AREA_M2 = 0.002
# Largest lift of an eave node that removes a sliver attic wall. A wall that needs more
# sits on a footprint edge of about 2 cm, which footprint preparation must fix.
MAX_SLIVER_EAVE_LIFT_M = 0.1


def _attic_walls(faces, polygon, part_id, base):
    """Close the attic shell with walls between the attic floor and the roof edge.

    Parameters
    ----------
    faces : list[list[list[float]]]
        Roof triangles of world (x, y, z) coordinates in metres.
    polygon : Polygon
        Planar part footprint in metres, with courtyard interiors.
    part_id : str
        Part identifier used to name facade edges.
    base : float
        Attic floor elevation in metres.

    Returns
    -------
    list[tuple[str, list[list[float]]]]
        Facade identity and vertices of each attic wall, in emission order.

    Notes
    -----
    Roof boundary vertices include ridge intersections and hole rings. Ridge and
    boundary nodes close gable and eave walls without mismatched cuts. Segments with no
    rise above the attic floor emit no wall.
    """
    from shapely.geometry import Point

    points = {tuple(v) for face in faces for v in face}
    walls = []
    for fid, a, b in facade_edges(polygon, part_id):
        line = LineString([a, b])
        candidates = []
        for x, y, z in points:
            if line.distance(Point(x, y)) < 1e-7:
                candidates.append((line.project(Point(x, y)), x, y, z))
        candidates = sorted(set(candidates))
        complete_wall = _unsplit_convex_attic_wall(candidates, base)
        if complete_wall is not None:
            walls.append((fid, complete_wall))
            continue
        for left, right in zip(candidates, candidates[1:]):
            _, x0, y0, z0 = left
            _, x1, y1, z1 = right
            if math.dist((x0, y0), (x1, y1)) < 1e-8 or max(z0, z1) - base < 1e-8:
                continue
            v = [[x0, y0, base], [x1, y1, base], [x1, y1, z1], [x0, y0, z0]]
            v = [p for i, p in enumerate(v) if math.dist(p, v[i - 1]) > 1e-8]
            walls.append((fid, v))
    return walls


def _lift_sliver_attic_walls(faces, polygon, part_id, base):
    """Raise the eave nodes of attic walls below the minimum area.

    Parameters
    ----------
    faces : list[list[list[float]]]
        Roof triangles from roof_faces; heights are changed in place.
    polygon : Polygon
        Planar part footprint in metres.
    part_id : str
        Part identifier used to name facade edges.
    base : float
        Attic floor elevation in metres.

    Returns
    -------
    tuple[list, dict or None]
        Roof triangles, and a record of the lifted nodes (count and largest lift in
        metres), or None when nothing changed.

    Raises
    ------
    ValueError
        An attic wall is below EnergyPlus's small-surface limit and needs a lift larger
        than MAX_SLIVER_EAVE_LIFT_M.

    Notes
    -----
    A short footprint edge, or an eave whose roof plane is only a centimetre or two
    above the attic floor, closes the shell with a wall that passes the edge checks
    but is smaller than EnergyPlus accepts (issue #92). Every roof node on such a wall
    is raised to at least ``MIN_ATTIC_WALL_AREA_M2 / edge length`` above the attic
    floor (and at least MIN_GENERATED_EDGE_M), so the wall reaches the minimum area.
    Plan (x, y) coordinates and projected roof coverage never change. Roof triangles
    stay planar with upward normals, and every wall is rebuilt from the same nodes, so
    the shell stays closed. Lifting only enlarges the neighbouring walls and roof
    clearance; lowering the eave instead can leave a small roof triangle lying on the
    attic floor. A wall that would need a larger lift is left as it is when
    EnergyPlus accepts its area, and rejected otherwise.
    """
    lifted = {}
    for _ in range(8):
        heights = {}
        for _, wall in _attic_walls(faces, polygon, part_id, base):
            area = properties(np.array(wall))[0]
            if area >= MIN_ATTIC_WALL_AREA_M2:
                continue
            plan = {(x, y) for x, y, _ in wall}
            length = max(math.dist(p, q) for p in plan for q in plan)
            target = max(MIN_ATTIC_WALL_AREA_M2 * (1 + 1e-6) / length, MIN_GENERATED_EDGE_M)
            if target > MAX_SLIVER_EAVE_LIFT_M:
                if area < ENERGYPLUS_SMALL_SURFACE_AREA_M2:
                    raise ValueError(
                        f"Attic wall of {part_id} has area {area:.2g} m2 on a "
                        f"{length:.3f} m footprint edge; run "
                        "epsm_core.preparation.prepare_geometry and review its acceptance"
                    )
                continue
            for xy in plan:
                heights[xy] = max(heights.get(xy, base), base + target)
        changed = False
        for face in faces:
            for p in face:
                xy = (p[0], p[1])
                if xy in heights and heights[xy] - p[2] > 1e-9:
                    lifted[xy] = max(lifted.get(xy, 0.0), heights[xy] - p[2])
                    p[2] = heights[xy]
                    changed = True
        if not changed:
            break
    if not lifted:
        return faces, None
    return faces, {"nodes": len(lifted), "maximum_lift_m": max(lifted.values())}


def backend_versions():
    """Report the installed optional straight-skeleton distribution version.

    Returns
    -------
    dict
        py_straight_skeleton version string, or None when absent.

    Notes
    -----
    Metadata discovery does not import or execute the geometry backend. The report
    contributes to compiler run identity.

    Examples
    --------
    Example::

        from epsm_core.roofs import backend_versions

        assert "py_straight_skeleton" in backend_versions()
    """

    try:
        return {"py_straight_skeleton": version("py_straight_skeleton")}
    except PackageNotFoundError:
        return {"py_straight_skeleton": None}


def skeleton(polygon):
    """Compute a straight skeleton from consistently oriented polygon rings.

    Parameters
    ----------
    polygon : Polygon
        Planar Shapely polygon in metres, with courtyard interiors retained where supported.

    Returns
    -------
    object
        Backend skeleton with nodes, faces and arc iterator.

    Raises
    ------
    ValueError
        Rejected conditions: Hip roofs and skeleton circulation require epsm_core[geometry].

    Notes
    -----
    Requires epsm_core[geometry]. Backend failures become ValueError with their original
    cause; no flat-roof fallback is supplied.

    Examples
    --------
    Install epsm_core[geometry] for the straight-skeleton backend.

    Example::

        from epsm_core.specs.geometry import Footprint
        from epsm_core.specs.geometry import GeometrySpec
        from epsm_core.roofs import skeleton

        geometry = GeometrySpec.from_footprint(
            Footprint.rectangle(10, 8), storeys=2, storey_height_m=3
        )
        polygon = geometry.footprints[0].polygon
        sk = skeleton(polygon)
    """

    # 1. Compute a straight skeleton from consistently oriented polygon rings.
    try:
        from py_straight_skeleton import compute_skeleton
    except ImportError as exc:
        raise ValueError(
            "Hip roofs and skeleton circulation require epsm_core[geometry]"
        ) from exc
    try:
        from shapely.geometry.polygon import orient

        p = orient(polygon, sign=1)
        return compute_skeleton(
            list(p.exterior.coords)[:-1], [list(r.coords)[:-1] for r in p.interiors]
        )
    except Exception as exc:
        raise ValueError(f"Straight skeleton failed: {exc}") from exc


def dominant_direction(polygon):
    """Find the long-axis angle of the minimum rotated rectangle.

    Parameters
    ----------
    polygon : Polygon
        Planar Shapely polygon in metres, with courtyard interiors retained where supported.

    Returns
    -------
    float
        Counterclockwise angle from +X in [0, 180).

    Notes
    -----
    Valid nondegenerate polygon input is required. Equal-length edges use tuple ordering for
    a deterministic tie-break.

    Examples
    --------
    Example::

        from epsm_core.roofs import dominant_direction

        from shapely.geometry import box

        assert dominant_direction(box(0, 0, 20, 10)) == 0
    """

    # 1. Find the long-axis angle of the minimum rotated rectangle.
    with np.errstate(divide="ignore", invalid="ignore"):
        points = list(polygon.minimum_rotated_rectangle.exterior.coords)
    edges = [(math.dist(a, b), a, b) for a, b in zip(points, points[1:])]
    _, a, b = max(edges)
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180


def _hip_faces(sk, base, slope):
    """Turn straight-skeleton faces into planar hip-roof faces.

    Parameters
    ----------
    sk : object
        Backend skeleton from :func:`skeleton`.
    base : float
        Eave elevation in metres in the current scene datum.
    slope : float
        Rise per metre of horizontal distance from the eave.

    Returns
    -------
    list
        Open rings of world (x, y, z) coordinates in metres, one per skeleton face.

    Notes
    -----
    Real footprints often have nearly parallel or nearly aligned edges, so the
    skeleton places two events a fraction of a millimetre apart, closer than the
    engine edge limit (MIN_EDGE_M) or within EnergyPlus's per-axis vertex
    tolerance (ENGINE_ENCLOSURE_TOLERANCE_M). Such nodes are joined into one,
    keeping a footprint corner where one takes part. Every face takes a
    joined node's height from the one kept node, so neighbouring faces still meet
    and the attic stays closed. A face around joined nodes can be out of plane by
    a few millimetres; :func:`roof_faces` splits it into triangles, which
    are planar. Roofs without such nodes are unchanged.

    Examples
    --------
    Within :func:`roof_faces`::

        faces = _hip_faces(skeleton(polygon), 6.0, math.tan(math.radians(30)))
    """

    # 1. Join nodes closer than the engine edge limit.
    rings = []
    for indices in sk.get_faces():
        # The backend supplies closed index rings. Our physical face
        # representation is open; interpret that contract at generation.
        if indices and indices[0] == indices[-1]:
            indices = indices[:-1]
        rings.append(list(indices))
    xy = {i: np.array([n.position.x, n.position.y]) for i, n in enumerate(sk.nodes)}
    parent = {i: i for i in xy}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # EnergyPlus merges vertices within 1 cm on every axis anywhere in a zone,
    # so join every such pair, not only the ends of one short arc.
    points = np.array([xy[i] for i in range(len(xy))])
    limit = max(MIN_EDGE_M, ENGINE_ENCLOSURE_TOLERANCE_M)
    for a in range(len(points)):
        offsets = points[a + 1 :] - points[a]
        near = np.flatnonzero(
            (np.linalg.norm(offsets, axis=1) < limit)
            | (np.abs(offsets) < ENGINE_ENCLOSURE_TOLERANCE_M).all(axis=1)
        )
        for b in near + a + 1:
            ra, rb = find(a), find(int(b))
            if ra != rb:
                # Keep a footprint corner (time 0) as the joined node.
                if sk.nodes[rb].time < sk.nodes[ra].time:
                    ra, rb = rb, ra
                parent[rb] = ra
    joined = {i for i in xy if find(i) != i}
    joined |= {find(i) for i in joined}

    # 2. Build each face from joined nodes.
    faces = []
    for ring in rings:
        nodes = []
        for i in map(find, ring):
            if not nodes or nodes[-1] != i:
                nodes.append(i)
        while len(nodes) > 1 and nodes[0] == nodes[-1]:
            nodes.pop()
        if len(nodes) < 3:
            continue
        faces.append([[*xy[i], base + sk.nodes[i].time * slope] for i in nodes])
    return faces


def _face_normal(v, triangulated_hip):
    """Check a roof face and return its unit normal.

    Parameters
    ----------
    v : list
        Open ring of (x, y, z) coordinates in metres.
    triangulated_hip : bool
        True for a hip face, whose triangles are emitted instead of the face.

    Returns
    -------
    numpy.ndarray
        Unit normal from the shared surface check, or for a hip face that is out of
        plane by less than MIN_EDGE_M, the area-weighted (Newell) normal.

    Raises
    ------
    ValueError
        Rejected conditions: those of :func:`epsm_core.surface_checks.properties`,
        except a hip face out of plane by less than MIN_EDGE_M.

    Examples
    --------
    Within :func:`roof_faces`::

        _face_normal([[0, 0, 0], [1, 0, 0], [0, 1, 0]], False)
    """

    try:
        return properties(np.array(v))[1]
    except ValueError as exc:
        if not triangulated_hip or str(exc) != "Nonplanar surface":
            raise
    v = np.array(v)
    normal = np.cross(v - v[0], np.roll(v, -1, axis=0) - v[0]).sum(axis=0)
    normal /= np.linalg.norm(normal)
    if np.max(np.abs((v - v[0]) @ normal)) > MIN_EDGE_M:
        raise ValueError("Nonplanar surface")
    return normal


def _ridge_offset(projections, mid):
    """Place a gable's splitting ridge where it cuts no too-short edge.

    Parameters
    ----------
    projections : numpy.ndarray
        Footprint corners projected across the ridge, in metres.
    mid : float
        Ridge position halfway between the eaves, in metres.

    Returns
    -------
    float
        ``mid`` unchanged when every corner lies on it (within 1e-9 m) or at
        least MIN_EDGE_M away. Otherwise the nearest position that meets this: through a nearby
        corner, or moved off the near corners in steps of MIN_EDGE_M.

    Notes
    -----
    A ridge that misses a corner by under the engine edge limit would cut a wall
    edge shorter than EnergyPlus accepts. Roof heights still peak halfway between
    the eaves, so a moved split line lowers the ridge by at most a few millimetres.

    Examples
    --------
    Within :func:`roof_faces`::

        _ridge_offset(np.array([-5.0, 0.004, 5.0]), 0.0)  # 0.004
    """

    def clear(position):
        # A corner within rounding of the line is on it: the split cuts there.
        gaps = np.abs(projections - position)
        return bool(np.all((gaps <= 1e-9) | (gaps >= MIN_EDGE_M)))

    if clear(mid):
        return mid
    gaps = np.abs(projections - mid)
    near = projections[(gaps > 1e-9) & (gaps < MIN_EDGE_M)]
    steps = [p - mid for p in near] + [
        sign * k * MIN_EDGE_M for k in range(1, 11) for sign in (-1, 1)
    ]
    for step in sorted(steps, key=abs):
        if clear(mid + step):
            return mid + step
    raise ValueError("Gable ridge cannot avoid footprint corners within 10 cm")


def roof_faces(polygon, roof, base, orientation=0):
    """Construct upward-oriented pitched roof triangles preserving footprint coverage.

    Parameters
    ----------
    polygon : Polygon
        Planar Shapely polygon in metres, with courtyard interiors retained where supported.
    roof : RoofSpec
        Effective pitched-roof geometry and direction controls.
    base : float
        Vertical elevation in metres in the current scene datum.
    orientation : float
        Clockwise scene orientation in degrees from the source frame. Default: ``0``.

    Returns
    -------
    list
        Triangles of world (x, y, z) coordinates in metres.

    Raises
    ------
    ValueError
        Rejected conditions: Roof has vertical or degenerate face; Invalid skeleton roof
        face; Roof faces overlap or fail to preserve footprint/courtyard coverage.

    Notes
    -----
    Intended for mono_pitch, gable or hip roofs. Gable direction denotes ridge azimuth,
    mono-pitch direction denotes upslope. Hip roofs use skeleton node heights. Degenerate
    facets are discarded only below tolerance; coverage and overlaps are checked
    independently.

    Examples
    --------
    Example::

        from epsm_core.roofs import roof_faces

        from shapely.geometry import box
        from epsm_core.specs import RoofSpec

        faces = roof_faces(box(0, 0, 20, 10), RoofSpec(shape="gable"), 6)
    """

    # 1. Construct upward-oriented pitched roof triangles preserving footprint coverage.
    slope = math.tan(math.radians(roof.pitch))
    faces = []
    if roof.shape == "hip":
        faces = _hip_faces(skeleton(polygon), base, slope)
    else:
        angle = (
            dominant_direction(polygon)
            if roof.direction_deg is None
            else 90 - roof.direction_deg - orientation
        )
        # Direction is the ridge for gables, upslope azimuth for mono-pitch.
        u = np.array([math.cos(math.radians(angle)), math.sin(math.radians(angle))])
        if roof.shape == "gable":
            u = np.array([-u[1], u[0]])
        coords = np.array(polygon.exterior.coords)
        lo, hi = min(coords @ u), max(coords @ u)
        mid = (lo + hi) / 2
        if roof.shape == "gable":
            mid = _ridge_offset(coords @ u, mid)

        def z(x, y):
            """Evaluate roof-plane elevation from the active projected slope direction.

            Parameters
            ----------
            x : float
                Local horizontal coordinate in metres.
            y : float
                Local second coordinate in metres; roof helpers use plan y, facade helpers use
                relative height.

            Returns
            -------
            float
                Height in metres above the scene datum.

            Notes
            -----
            Captures base, slope and projected footprint span. Gables use the nearer eave distance;
            mono-pitch uses one upslope distance.

            Examples
            --------
            Within the enclosing operation, after its captured state has been initialized::

                z(0, 0)
            """

            distance = np.array([x, y]) @ u - lo
            if roof.shape == "gable":
                distance = min(distance, hi - lo - distance)
            height = max(0, float(distance)) * slope
            # EPSM Core/EnergyPlus 24.2 generated-edge contract: skewed eaves can
            # create sub-centimetre vertical wall edges. Collapse only generated
            # heights below that existing limit, consistently in roof and wall.
            # Source x/y and projected footprint coverage are never changed.
            return base if height < MIN_GENERATED_EDGE_M else base + height

        patches = [polygon]
        if roof.shape == "gable":
            # Keep the finite ridge splitter near this footprint. Its projected
            # offset along u is mid, but the orthogonal coordinate must come from
            # the polygon rather than the global coordinate origin.
            centroid = np.array([polygon.centroid.x, polygon.centroid.y])
            center = centroid + u * (mid - centroid @ u)
            direction = np.array([-u[1], u[0]])
            reach = max(1, polygon.length) * 4
            patches = list(
                split(
                    polygon,
                    LineString(
                        [center - direction * reach, center + direction * reach]
                    ),
                ).geoms
            )
        for patch in patches:
            for t in constrained_delaunay_triangles(patch).geoms:
                faces.append([[x, y, z(x, y)] for x, y in list(t.exterior.coords)[:-1]])
    # 2. Normalize facet orientation and independently track projected roof coverage.
    footprints = []
    normalized = []
    for v in faces:
        # Plane clipping at a reflex corner can produce a numerical sliver.
        # Coverage is checked independently below, so discarding sub-tolerance
        # facets cannot silently remove a material piece of the roof.
        if Polygon([(x, y) for x, y, _ in v]).area <= 1e-10:
            continue
        # A whole facet collapsed onto the attic floor has zero clearance and
        # duplicates a thermal boundary. Do not lift a tiny facet (which can
        # produce engine-rejected small walls) or delete it and lose roof area.
        # Preserve the existing edge treatment for facets with positive clearance.
        if max(point[2] for point in v) - base <= 1e-8:
            raise ValueError(
                "Pitched roof facet has zero attic clearance after generated-edge "
                "handling; run epsm_core.preparation.prepare_geometry and review its acceptance"
            )
        normal = _face_normal(v, roof.shape == "hip")
        if normal[2] < 0:
            v = v[::-1]
        if abs(normal[2]) < 1e-8:
            raise ValueError("Roof has vertical or degenerate face")
        q = Polygon([(x, y) for x, y, _ in v])
        if not q.is_valid:
            raise ValueError("Invalid skeleton roof face")
        # Triangulation ensures EnergyPlus receives convex planar facets.
        origin = np.array(v[0])
        n = _face_normal(v, roof.shape == "hip")
        node_heights = {(x, y): z for x, y, z in v}
        for t in constrained_delaunay_triangles(q).geoms:
            if t.area <= 1e-10:
                continue
            triangle = []
            for x, y in list(t.exterior.coords)[:-1]:
                z = (
                    node_heights[(x, y)]
                    if (x, y) in node_heights
                    else origin[2]
                    - (n[0] * (x - origin[0]) + n[1] * (y - origin[1])) / n[2]
                )
                triangle.append([x, y, float(z)])
            if properties(np.array(triangle))[1][2] < 0:
                triangle.reverse()
            normalized.append(triangle)
        footprints.append(q)
    # 3. Reject missing or overlapping projected roof area, including courtyards.
    union = unary_union(footprints)
    if (
        union.symmetric_difference(polygon).area > max(1e-7, polygon.area * 1e-8)
        or sum(p.area for p in footprints) - union.area > 1e-7
    ):
        raise ValueError(
            "Roof faces overlap or fail to preserve footprint/courtyard coverage"
        )
    return normalized


def apply_roofs(spec, polygons, graph):
    """Replace provisional attic shells with validated pitched roof and wall facets.

    Parameters
    ----------
    spec : BuildingSpec
        Validated building input; geometry-only helpers also accept an object exposing the
        fields they consume.
    polygons : sequence of Polygon
        Local metric footprints in the same order as geometry.parts.
    graph : SurfaceGraph
        Mutable resolved surfaces, zone metrics, internal slabs and geometry reports.

    Returns
    -------
    SurfaceGraph
        The same graph after in-place surface and zone updates.

    Raises
    ------
    ValueError
        Rejected conditions: Pitched roof has no attic cell.

    Notes
    -----
    Touching pitched parts are rejected because intersecting roof ownership is not inferred.
    Updates attic volume by integrating triangular roof heights above the base.

    Examples
    --------
    Supply a validated BuildingSpec as ``building``; a resolved SurfaceGraph as ``graph``
    from the same building and coordinate frame.

    Example::

        from epsm_core.specs.geometry import Footprint
        from epsm_core.specs.geometry import GeometrySpec
        from epsm_core.roofs import apply_roofs
        from epsm_core.geometry import local_polygons

        geometry = GeometrySpec.from_footprint(
            Footprint.rectangle(10, 8), storeys=2, storey_height_m=3
        )
        polygons, origin = local_polygons(geometry)
        graph = apply_roofs(building, polygons, graph)
    """

    # 1. Replace provisional attic shells with validated pitched roof and wall facets.
    from .topology import Surface

    for part, polygon in zip(spec.geometry.parts, polygons):
        roof = part.roof or spec.geometry.roof
        if roof.shape == "flat":
            continue
        for other, q in zip(spec.geometry.parts, polygons):
            if (
                other.identifier != part.identifier
                and polygon.boundary.intersection(q.boundary).length > 1e-7
            ):
                raise ValueError(
                    f"Pitched roof on touching part {part.identifier}: combine equal-height footprints or supply separated roof parts; intersecting part roofs are not inferred"
                )
        # 2. Replace only the active part's provisional attic shell, retaining its floor
        # boundary.
        old = [
            f
            for f in graph.surfaces
            if f.part_id == part.identifier and f.cell_kind == "attic"
        ]
        if not old:
            raise ValueError("Pitched roof has no attic cell")
        zone = old[0].zone
        # A conditioned attic's roof and gable walls are its insulated envelope.
        heated = roof.topology == "conditioned_attic" and part.conditioned
        base = part.storey_elevations_m[-1]
        faces = roof_faces(polygon, roof, base, spec.geometry.orientation_deg)
        faces, lifted = _lift_sliver_attic_walls(faces, polygon, part.identifier, base)
        if lifted:
            graph.approximations.append(
                {
                    "kind": "sliver_attic_wall_removal",
                    "part_id": part.identifier,
                    "minimum_area_m2": MIN_ATTIC_WALL_AREA_M2,
                    "lifted_nodes": lifted["nodes"],
                    "maximum_adjustment_m": lifted["maximum_lift_m"],
                    "source_xy_changed": False,
                    "basis": "EnergyPlus 24.2 small-surface warning below 0.001 m2",
                    "operation": "lift_eave_nodes_of_subminimum_attic_walls",
                }
            )
        if roof.shape in ("gable", "mono_pitch"):
            graph.approximations.append(
                {
                    "kind": "generated_eave_height_resolution",
                    "part_id": part.identifier,
                    "maximum_adjustment_m": MIN_GENERATED_EDGE_M,
                    "source_xy_changed": False,
                    "basis": "EnergyPlus 24.2 minimum generated edge contract",
                    "operation": "collapse_subminimum_rises_reject_zero_clearance_facets",
                }
            )
        graph.surfaces[:] = [
            f
            for f in graph.surfaces
            if not (
                f.part_id == part.identifier
                and f.cell_kind == "attic"
                and f.kind in ("Roof", "Wall")
            )
        ]

        def add(v, kind, index, fid=""):
            """Append one validated attic roof or wall face to the enclosing graph.

            Parameters
            ----------
            v : array_like
                Ordered three-dimensional metric surface vertices; winding controls the normal.
            kind : str
                Surface, object or region classification consumed by the enclosing builder.
            index : int
                Zero-based index in the enclosing registry or generated face sequence.
            fid : str
                Original facade identity to attach to an attic wall; empty for roof facets. Default:
                ``''``.

            Returns
            -------
            None
                Adds a Surface with the active part and attic zone identity.

            Notes
            -----
            Computes geometric area before insertion; weather_shell is used for the unconditioned
            attic exterior.

            Examples
            --------
            Within the enclosing operation, after its captured state has been initialized::

                add(faces[0], "Roof", 0)
            """

            # 1. Append one validated attic roof or wall face to the enclosing graph.
            area = properties(np.array(v))[0]
            graph.surfaces.append(
                Surface(
                    f"{part.identifier}_attic_{kind}_{index}",
                    zone,
                    graph.vertex_pool.ring(v),
                    kind,
                    shell_role,
                    "Outdoors",
                    part_id=part.identifier,
                    facade_id=fid,
                    storey=part.floors,
                    area=area,
                    cell_kind="attic",
                )
            )

        for i, v in enumerate(faces):
            shell_role = "top" if heated else "weather_shell"
            add(v, "Roof", i)
        # 3. Close gable/edge walls from ridge and boundary nodes (see _attic_walls).
        for wi, (fid, v) in enumerate(_attic_walls(faces, polygon, part.identifier, base)):
            shell_role = "wall" if heated else "weather_shell"
            add(v, "Wall", wi, fid)
        # 4. Integrate triangular heights to update actual attic volume rather than the
        # placeholder extrusion.
        volume = sum(
            Polygon([(x, y) for x, y, _ in v]).area * sum(z - base for _, _, z in v) / 3
            for v in faces
        )
        data = graph.zones[zone]
        ridge = max(z for face in faces for _, _, z in face)
        if heated:
            # A conditioned attic may share its zone with the storeys below (whole-building
            # zoning): swap only the provisional attic extrusion for the actual shell volume.
            data["volume_m3"] += volume - polygon.area * roof.attic_height_m
            provisional = base + roof.attic_height_m
            data["elevations_m"] = sorted(
                {e for e in data["elevations_m"] if abs(e - provisional) > 1e-9} | {ridge})
        else:
            # A cold attic always has its own zone, including in whole-building mode.
            data["volume_m3"] = volume
            data["elevations_m"] = [base, ridge]
        data["roof_shape"] = roof.shape
    return graph
