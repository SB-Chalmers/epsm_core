"""Compile auditable Kiva foundations without changing envelope constructions.

The exterior perimeter is taken from the union of resolved building footprints;
shared zone edges are not exterior. A zone floor with a courtyard hole or several
disconnected components is split into hole-free pieces, each with its own
``Foundation:Kiva`` object, because EnergyPlus accepts neither a floor surface
with a hole nor two floors of one zone on the same foundation.
"""

from __future__ import annotations

from collections import defaultdict
from math import hypot

from shapely.errors import ShapelyError
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import split, unary_union

from .failures import GEOMETRY_INVARIANT_FAILURE, CompilationError
from .vertex_order import clean_generated_ring, serialize_vertices


def apply_kiva(model, envelope, footprints):
    """Return the foundation report after converting emitted ground surfaces."""
    cfg = envelope.foundation
    surfaces = model["BuildingSurface:Detailed"]
    ground = {n: s for n, s in surfaces.items() if s["outside_boundary_condition"] == "Ground"}
    by_zone = defaultdict(list)
    for name, obj in ground.items():
        if obj["surface_type"] == "Floor":
            by_zone[obj["zone_name"]].append((name, obj))
    if not by_zone:
        raise CompilationError(GEOMETRY_INVARIANT_FAILURE, "Kiva requires a ground-contact floor")

    checked = check_kiva_floor_geometry(by_zone, envelope)

    def polygon(obj):
        return Polygon(
            [(v["vertex_x_coordinate"], v["vertex_y_coordinate"]) for v in obj["vertices"]]
        )

    # Use the resolved footprint, not the tessellated-floor union: floating-point
    # slivers between rotated partitions must never become exposed perimeter.
    exterior = unary_union(footprints).boundary
    assignments, removed = [], []

    def floor_vertices(shape, z):
        # Preserve the downward normal, area and zone volume.
        vertices = serialize_vertices(
            clean_generated_ring(
                (x, y, z) for x, y in list(orient(shape, sign=-1).exterior.coords)[:-1]
            )
        )
        return [
            dict(vertex_x_coordinate=x, vertex_y_coordinate=y, vertex_z_coordinate=h)
            for x, y, h in vertices
        ]

    def wall_edge(wall):
        xy = [(v["vertex_x_coordinate"], v["vertex_y_coordinate"]) for v in wall["vertices"]]
        return max(
            zip(xy, xy[1:] + xy[:1]),
            key=lambda edge: hypot(edge[1][0] - edge[0][0], edge[1][1] - edge[0][1]),
        )

    def add_foundation(foundation, name, exposed):
        fields = dict(
            wall_height_above_grade=cfg.wall_height_above_grade_m,
            wall_depth_below_slab=cfg.wall_depth_below_slab_m,
        )
        if cfg.footing_material is not None:
            fields["footing_depth"] = cfg.footing_depth_m
            material = cfg.footing_material
            material_name = "kiva_footing"
            model.setdefault("Material", {})[material_name] = dict(
                roughness=material.roughness,
                thickness=cfg.footing_width_m,
                conductivity=material.conductivity_w_mk,
                density=material.density_kg_m3,
                specific_heat=material.specific_heat_j_kgk,
                thermal_absorptance=material.thermal_absorptance,
                solar_absorptance=material.solar_absorptance,
                visible_absorptance=material.visible_absorptance,
            )
            fields["footing_material_name"] = material_name
        if cfg.footing_wall is not None:
            names = []
            for i, layer in enumerate(cfg.footing_wall.layers):
                n = f"kiva_footing_wall_{i}"
                m = layer.material
                model.setdefault("Material", {})[n] = dict(
                    roughness=m.roughness,
                    thickness=layer.thickness_m,
                    conductivity=m.conductivity_w_mk,
                    density=m.density_kg_m3,
                    specific_heat=m.specific_heat_j_kgk,
                    thermal_absorptance=m.thermal_absorptance,
                    solar_absorptance=m.solar_absorptance,
                    visible_absorptance=m.visible_absorptance,
                )
                names.append(n)
            model.setdefault("Construction", {})["kiva_footing_wall"] = {
                ("outside_layer" if i == 0 else f"layer_{i + 1}"): n for i, n in enumerate(names)
            }
            fields["footing_wall_construction_name"] = "kiva_footing_wall"
        model.setdefault("Foundation:Kiva", {})[foundation] = fields
        model.setdefault("SurfaceProperty:ExposedFoundationPerimeter", {})[name + "_perimeter"] = (
            dict(
                surface_name=name,
                exposed_perimeter_calculation_method="TotalExposedPerimeter",
                total_exposed_perimeter=exposed,
            )
        )

    splits = []
    for zone, floors in sorted(by_zone.items()):
        merged, heights, pieces = checked[zone]
        z = next(iter(heights))
        name, floor = floors[0]
        # A 10 nm matching tolerance handles rotated collinear edges. It changes
        # only boundary matching; no surface vertex or footprint is moved.
        exterior_length = exterior.intersection(merged.buffer(1e-8)).length
        if exterior_length < 1e-6:
            exterior_length = 0.0
        zone_walls = [
            (wall_name, wall)
            for wall_name, wall in ground.items()
            if wall["zone_name"] == zone and wall["surface_type"] == "Wall"
        ]
        if len(pieces) > 1:
            # EnergyPlus accepts neither a floor with a hole nor two floors of
            # one zone on the same foundation: every piece gets its own.
            for other, _ in floors:
                del surfaces[other]
                removed.append(other)
            piece_names = [f"{zone}_kiva_floor_{i + 1}" for i in range(len(pieces))]
            foundations = [f"{zone}_kiva_{i + 1}" for i in range(len(pieces))]
            outlines = []
            for piece_name, piece in zip(piece_names, pieces):
                if piece_name in surfaces:
                    raise CompilationError(
                        GEOMETRY_INVARIANT_FAILURE, f"Kiva floor name is already used: {piece_name}"
                    )
                vertices = floor_vertices(piece, z)
                surfaces[piece_name] = dict(
                    floor, vertices=vertices, number_of_vertices=len(vertices)
                )
                outlines.append(polygon(surfaces[piece_name]))
            # Cut edges are internal: each exterior edge belongs to one piece.
            borders = [exterior.intersection(piece.buffer(1e-8)).length for piece in pieces]
            # Each ground wall follows the piece it borders. EnergyPlus measures
            # a wall along the floor plane, so a wall that crosses a cut stays
            # whole: it goes to the bordering piece furthest below its area share.
            areas = [piece.area for piece in pieces]
            wall_lengths, piece_walls, crossing = [0.0] * len(pieces), [[] for _ in pieces], []
            for wall_name, wall in zone_walls:
                a, b = wall_edge(wall)
                edge = LineString([a, b])
                bordered = [
                    i for i, piece in enumerate(pieces)
                    if edge.intersection(piece.buffer(1e-7)).length > 1e-4
                ] or [min(range(len(pieces)), key=lambda i: (pieces[i].distance(edge), i))]
                if len(bordered) > 1:
                    crossing.append((-edge.length, wall_name, bordered))
                    continue
                wall_lengths[bordered[0]] += edge.length
                piece_walls[bordered[0]].append(wall_name)
            total_wall_length = sum(wall_lengths) - sum(c[0] for c in crossing)
            for negative_length, wall_name, bordered in sorted(crossing):
                index = max(
                    bordered,
                    key=lambda i: (
                        total_wall_length * areas[i] / merged.area - wall_lengths[i], -i
                    ),
                )
                wall_lengths[index] -= negative_length
                piece_walls[index].append(wall_name)
            for index, names in enumerate(piece_walls):
                for wall_name in names:
                    ground[wall_name]["outside_boundary_condition"] = "Foundation"
                    ground[wall_name]["outside_boundary_condition_object"] = foundations[index]
            target = exterior_length * cfg.exposed_perimeter_fraction
            caps = [outline.length for outline in outlines]
            if zone_walls and abs(target - sum(wall_lengths)) <= 0.001:
                # Kiva weights each wall by its length over its own floor's
                # exposed perimeter, so a basement piece is exposed along
                # exactly the walls that reference its foundation.
                basis = "ground_wall_length"
                exposed, unallocated = _share(sum(wall_lengths), wall_lengths, caps)
            else:
                # Equal area over exposed perimeter gives every piece the 2D
                # Kiva model that the unsplit floor would have had.
                basis = "floor_area"
                exposed, unallocated = _share(target, areas, caps)
            for i, piece_name in enumerate(piece_names):
                add_foundation(foundations[i], piece_name, exposed[i])
                surfaces[piece_name]["outside_boundary_condition"] = "Foundation"
                surfaces[piece_name]["outside_boundary_condition_object"] = foundations[i]
                assignments.append(
                    dict(
                        foundation=foundations[i],
                        zone=zone,
                        floor=piece_name,
                        floor_area_m2=pieces[i].area,
                        geometric_exterior_perimeter_m=borders[i],
                        exposed_perimeter_m=exposed[i],
                    )
                )
            splits.append(
                dict(
                    zone=zone,
                    zone_floor=name,
                    replaced_floors=sorted(n for n, _ in floors),
                    floor_area_m2=merged.area,
                    holes=sum(len(part.interiors) for part in getattr(merged, "geoms", (merged,))),
                    components=len(getattr(merged, "geoms", (merged,))),
                    geometric_exterior_perimeter_m=exterior_length,
                    exposed_perimeter_m=sum(exposed),
                    unallocated_exposed_perimeter_m=unallocated,
                    exposed_perimeter_basis=basis,
                    pieces=[
                        dict(
                            floor=piece_names[i],
                            foundation=foundations[i],
                            floor_area_m2=pieces[i].area,
                            exposed_perimeter_m=exposed[i],
                            ground_walls=sorted(piece_walls[i]),
                        )
                        for i in range(len(pieces))
                    ],
                )
            )
            continue
        if len(floors) > 1:
            floor["vertices"] = floor_vertices(merged, z)
            floor["number_of_vertices"] = len(floor["vertices"])
            for other, _ in floors[1:]:
                del surfaces[other]
                removed.append(other)
        # Matching tolerance may make the measured exterior slightly longer
        # than the emitted floor perimeter. Kiva rejects an exposed value above
        # that exact serialized floor boundary.
        exposed = min(exterior_length * cfg.exposed_perimeter_fraction, polygon(floor).length)
        ground_wall_length = 0.0
        for _, wall in zone_walls:
            a, b = wall_edge(wall)
            ground_wall_length += hypot(b[0] - a[0], b[1] - a[1])
        # Rotated, segmented basement walls can differ from the exterior by a
        # fraction of a millimetre. When they agree physically, use the emitted
        # wall lengths so Kiva's instance weights sum to one without warnings.
        if ground_wall_length and abs(exposed - ground_wall_length) <= 0.001:
            exposed = min(ground_wall_length, polygon(floor).length)
        foundation = zone + "_kiva"
        add_foundation(foundation, name, exposed)
        for obj in ground.values():
            if obj["zone_name"] == zone:
                obj["outside_boundary_condition"] = "Foundation"
                obj["outside_boundary_condition_object"] = foundation
        assignments.append(
            dict(
                foundation=foundation,
                zone=zone,
                floor=name,
                floor_area_m2=merged.area,
                geometric_exterior_perimeter_m=exterior_length,
                exposed_perimeter_m=exposed,
            )
        )
    if any(obj["outside_boundary_condition"] == "Ground" for obj in surfaces.values()):
        raise CompilationError(GEOMETRY_INVARIANT_FAILURE, "Kiva has unassigned ground surfaces")
    model.pop("Site:GroundTemperature:BuildingSurface", None)
    settings = dict(
        soil_conductivity=cfg.soil_conductivity_w_mk,
        soil_density=cfg.soil_density_kg_m3,
        soil_specific_heat=cfg.soil_specific_heat_j_kgk,
        ground_solar_absorptivity=0.9,
        ground_thermal_absorptivity=0.9,
        ground_surface_roughness=0.03,
        far_field_width=cfg.far_field_width_m,
        deep_ground_boundary_condition=cfg.deep_ground_boundary,
        deep_ground_depth=cfg.deep_ground_depth_m,
        minimum_cell_dimension=0.02,
        maximum_cell_growth_coefficient=1.5,
        simulation_timestep="Hourly",
    )
    model["Foundation:Kiva:Settings"] = {"foundation_settings": settings}
    return dict(
        method="kiva",
        source=cfg.source,
        inputs=cfg.model_dump(mode="json"),
        settings=settings,
        assignments=assignments,
        merged_ground_faces=sorted(removed),
        split_floors=splits,
        perimeter_matching_tolerance_m=1e-8,
        generated_ring_cleanup_tolerance_m=1e-8,
        assumptions=[
            "Soil is unmeasured unless source states otherwise",
            "Exterior perimeter is fully exposed unless scaled explicitly; neighbouring foundations are not inferred",
            "No footing block is added unless a material is supplied; unspecified foundation wall uses EnergyPlus 24.2 defaults",
            *(
                [
                    "A zone floor with a hole or several components is split into hole-free pieces on separate foundations; cut edges are never exposed"
                ]
                if splits
                else []
            ),
        ],
        legacy_18c_boundary_inactive=True,
    )


def check_kiva_floor_geometry(by_zone, envelope):
    """Validate Kiva floor unions shared by preflight and compiler mutation.

    ``by_zone`` maps zone names to ``(name, surface)`` pairs. Surfaces use the same
    dictionary shape as emitted ``BuildingSurface:Detailed`` objects.
    """
    if not by_zone:
        raise CompilationError(GEOMETRY_INVARIANT_FAILURE, "Kiva requires a ground-contact floor")

    def polygon(obj):
        return Polygon(
            [(v["vertex_x_coordinate"], v["vertex_y_coordinate"]) for v in obj["vertices"]]
        )

    checked = {}
    for zone, floors in sorted(by_zone.items()):
        constructions = {obj["construction_name"] for _, obj in floors}
        heights = {round(v["vertex_z_coordinate"], 7) for _, obj in floors for v in obj["vertices"]}
        if len(constructions) != 1 or len(heights) != 1:
            raise CompilationError(
                GEOMETRY_INVARIANT_FAILURE,
                f"Kiva floor in {zone} must be coplanar with one construction",
            )
        pieces = [polygon(obj) for _, obj in floors]
        merged = unary_union(pieces).simplify(1e-8)
        if merged.geom_type not in ("Polygon", "MultiPolygon"):
            raise CompilationError(
                GEOMETRY_INVARIANT_FAILURE, f"Kiva floor in {zone} is not a polygon"
            )
        if abs(merged.area - sum(piece.area for piece in pieces)) > 1e-6:
            raise CompilationError(GEOMETRY_INVARIANT_FAILURE, f"Overlapping Kiva floors in {zone}")
        z = next(iter(heights))
        if envelope.foundation.deep_ground_depth_m <= max(0, -z) + sum(
            layer.thickness_m for layer in envelope.ground.layers
        ):
            raise CompilationError(
                GEOMETRY_INVARIANT_FAILURE, "Kiva deep boundary must be below the slab bottom"
            )
        try:
            checked[zone] = (merged, heights, split_kiva_floor(merged))
        except (ValueError, ShapelyError) as error:
            raise CompilationError(
                GEOMETRY_INVARIANT_FAILURE,
                f"Kiva floor in {zone} cannot be split into hole-free pieces ({error}); "
                "use explicit prescribed temperatures",
            ) from error
    return checked


def split_kiva_floor(floor):
    """Return hole-free simple polygons that tile one zone's ground floor.

    A ``Polygon`` without holes is returned unchanged as the only piece. Each
    disconnected component is its own piece. A component with a hole is cut by
    a straight line through the centroid of its largest hole, parallel to the
    long side of the component's minimum rotated rectangle, and the cut repeats
    until no piece has an interior ring. Existing vertices are retained; a cut
    adds vertices only where it crosses the boundary.

    Raises
    ------
    ValueError
        If no cut gives valid pieces whose areas sum to the floor area within
        1e-6 m².
    """
    if floor.geom_type == "Polygon" and not floor.interiors:
        return [floor]
    originals = [
        point
        for part in getattr(floor, "geoms", (floor,))
        for ring in (part.exterior, *part.interiors)
        for point in ring.coords
    ]

    def restore(shape):
        # Noding can leave a twin a few ulp from an existing vertex.
        ring = []
        for x, y in list(shape.exterior.coords)[:-1]:
            point = min(originals, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)
            if hypot(point[0] - x, point[1] - y) > 1e-7:
                point = (x, y)
            if not ring or point != ring[-1]:
                ring.append(point)
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring.pop()
        return Polygon(ring) if len(ring) >= 3 else Polygon()

    def cut(shape, along_long_side):
        hole = max(
            (Polygon(ring) for ring in shape.interiors), key=lambda h: (h.area, h.bounds)
        )
        centre = hole.centroid if hole.contains(hole.centroid) else hole.representative_point()
        box = list(shape.minimum_rotated_rectangle.exterior.coords)
        sides = [(box[i + 1][0] - box[i][0], box[i + 1][1] - box[i][1]) for i in (0, 1)]
        sides.sort(key=lambda d: hypot(*d), reverse=along_long_side)
        dx, dy = sides[0]
        scale = 2 * hypot(*sides[0], *sides[1]) / hypot(dx, dy)
        line = LineString(
            [
                (centre.x - dx * scale, centre.y - dy * scale),
                (centre.x + dx * scale, centre.y + dy * scale),
            ]
        )
        parts = [part for part in split(shape, line).geoms if part.area > 1e-9]
        if len(parts) < 2 or abs(sum(part.area for part in parts) - shape.area) > 1e-6:
            raise ValueError("a cut through a hole left the floor in one piece")
        return parts

    def simple_pieces(along_long_side):
        pending, done = list(getattr(floor, "geoms", (floor,))), []
        while pending:
            shape = pending.pop()
            if shape.interiors:
                pending.extend(cut(shape, along_long_side))
                continue
            shape = restore(shape)
            if shape.is_empty or not shape.is_valid or shape.area <= 1e-6:
                raise ValueError("a cut left a degenerate piece")
            done.append(shape)
        if abs(sum(piece.area for piece in done) - floor.area) > 1e-6:
            raise ValueError("pieces do not tile the floor")
        return sorted(done, key=lambda piece: piece.bounds)

    try:
        return simple_pieces(True)
    except (ValueError, ShapelyError):
        return simple_pieces(False)


def _share(total, weights, caps):
    """Share ``total`` by weight under per-item caps; return shares and the excess.

    A share above its cap stays at the cap and its excess goes to the others by
    weight. The second value is what no item could take.
    """
    shares, remaining = [0.0] * len(weights), total
    free = [i for i, weight in enumerate(weights) if weight > 0]
    while free and remaining > 0:
        weight = sum(weights[i] for i in free)
        over = [i for i in free if shares[i] + remaining * weights[i] / weight > caps[i]]
        if not over:
            for i in free:
                shares[i] += remaining * weights[i] / weight
            return shares, 0.0
        for i in over:
            remaining -= caps[i] - shares[i]
            shares[i] = caps[i]
        free = [i for i in free if i not in over]
    return shares, max(remaining, 0.0)
