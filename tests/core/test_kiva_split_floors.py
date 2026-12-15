"""Zone floors with a courtyard hole or several components under Kiva."""

import math
from itertools import combinations

import pytest
from shapely import affinity
from shapely.geometry import MultiPolygon, Point, Polygon, box

from epsm_core.compiler import EnergyPlusCompiler
from epsm_core.preflight import preflight_energyplus
from epsm_core.specs import FoundationSpec
from epsm_core.foundations import _share, apply_kiva, split_kiva_floor
from epsm_core.specs import Footprint, ZoningSpec

ANGLES = [0, 37, 181]


def h_with_courtyard():
    # The bridge spans x 12..48 and y 10..40, deep enough to keep a core ring
    # around the courtyard under perimeter/core zoning.
    outline = Footprint.h_shape(60, 50, 12, 30)
    return Footprint(exterior=outline.exterior, holes=(((26, 22), (34, 22), (34, 28), (26, 28)),))


FOOTPRINTS = {
    "courtyard": lambda: Footprint.courtyard(30, 30, 10, 10),
    "h_with_courtyard": h_with_courtyard,
}

FLOORS = {
    "courtyard": Polygon(box(0, 0, 30, 30).exterior, [box(10, 10, 20, 20).exterior]),
    "off_centre_courtyard": Polygon(box(0, 0, 40, 30).exterior, [box(4, 5, 12, 22).exterior]),
    "diamond_courtyard": Polygon(
        box(0, 0, 30, 30).exterior, [[(15, 8), (22, 15), (15, 22), (8, 15)]]
    ),
    "two_courtyards": Polygon(
        box(0, 0, 60, 30).exterior, [box(10, 10, 20, 20).exterior, box(35, 8, 50, 16).exterior]
    ),
    "two_components": MultiPolygon([box(0, 0, 30, 20), box(40, 0, 50, 10)]),
    "courtyard_and_component": MultiPolygon(
        [Polygon(box(0, 0, 30, 30).exterior, [box(10, 10, 20, 20).exterior]), box(40, 0, 50, 10)]
    ),
}


def outline(surface):
    return Polygon(
        [(v["vertex_x_coordinate"], v["vertex_y_coordinate"]) for v in surface["vertices"]]
    )


def assert_tiles(pieces, area):
    assert all(
        piece.geom_type == "Polygon" and piece.is_valid and not piece.interiors
        for piece in pieces
    )
    assert sum(piece.area for piece in pieces) == pytest.approx(area, abs=1e-6)
    assert all(a.intersection(b).area < 1e-9 for a, b in combinations(pieces, 2))


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("shape", sorted(FLOORS))
def test_pieces_tile_the_floor_without_holes(shape, angle):
    floor = affinity.rotate(FLOORS[shape], angle, origin=(3, -7))
    pieces = split_kiva_floor(floor)
    assert_tiles(pieces, floor.area)
    holes = sum(len(part.interiors) for part in getattr(floor, "geoms", (floor,)))
    components = len(getattr(floor, "geoms", (floor,)))
    assert len(pieces) >= components + (1 if holes else 0)
    # Vertices that existed before the cut are kept exactly.
    before = {
        point
        for part in getattr(floor, "geoms", (floor,))
        for ring in (part.exterior, *part.interiors)
        for point in ring.coords
    }
    kept = {point for piece in pieces for point in piece.exterior.coords}
    assert before <= kept
    assert split_kiva_floor(floor) == pieces


def test_simple_floor_is_not_split():
    floor = Polygon([(0, 0), (30, 0), (30, 20), (10, 20), (10, 8), (0, 8)])
    assert split_kiva_floor(floor) == [floor]


def test_exposed_perimeter_share_respects_caps():
    assert _share(160, [400, 400], [100, 100]) == ([80, 80], 0)
    # The first piece cannot take its area share; the second takes the excess.
    assert _share(140, [600, 100], [100, 40]) == ([100, 40], 0)
    shares, unallocated = _share(150, [600, 100], [100, 40])
    assert shares == [100, 40] and unallocated == pytest.approx(10)
    assert _share(0, [1, 1], [5, 5]) == ([0, 0], 0)


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("basement", [0, 2.5])
@pytest.mark.parametrize("zoning", ["per_storey", "whole_building", "perimeter_core"])
@pytest.mark.parametrize("shape", sorted(FOOTPRINTS))
def test_courtyard_floors_compile_under_kiva(building, energyplus, shape, zoning, basement, angle):
    footprint = FOOTPRINTS[shape]()
    b = building.updated(
        geometry=building.geometry.updated(
            parts=(building.geometry.parts[0].updated(footprint=footprint),),
            zoning=ZoningSpec(mode=zoning),
            basement_depth_m=basement,
            orientation_deg=angle,
        )
    )
    assert preflight_energyplus(b)
    model, report = EnergyPlusCompiler(energyplus).compile(b)
    foundation = report.data["foundation"]
    surfaces = model["BuildingSurface:Detailed"]
    perimeters = {
        obj["surface_name"]: obj["total_exposed_perimeter"]
        for obj in model["SurfaceProperty:ExposedFoundationPerimeter"].values()
    }
    assert foundation["split_floors"]
    assert not any(s["outside_boundary_condition"] == "Ground" for s in surfaces.values())
    for split in foundation["split_floors"]:
        names = [piece["floor"] for piece in split["pieces"]]
        pieces = [outline(surfaces[name]) for name in names]
        assert_tiles(pieces, split["floor_area_m2"])
        assert not set(split["replaced_floors"]) & set(surfaces)
        assert set(names) <= set(report.data["surfaces"])
        assert set(names) <= {face["surface"] for face in report.data["ground_surfaces"]}
        # Every floor of the zone has its own Foundation:Kiva object.
        foundations = [surfaces[name]["outside_boundary_condition_object"] for name in names]
        assert len(set(foundations)) == len(names)
        assert set(foundations) <= set(model["Foundation:Kiva"])
        assert foundations == [piece["foundation"] for piece in split["pieces"]]
        exposed = [perimeters[name] for name in names]
        assert exposed == [piece["exposed_perimeter_m"] for piece in split["pieces"]]
        assert sum(exposed) == pytest.approx(split["geometric_exterior_perimeter_m"], abs=1e-6)
        assert split["unallocated_exposed_perimeter_m"] == 0
        for piece, length, shape_outline in zip(split["pieces"], exposed, pieces):
            assert length <= shape_outline.length + 1e-8
            if split["exposed_perimeter_m"]:
                assert piece["floor_area_m2"] / length == pytest.approx(
                    split["floor_area_m2"] / split["exposed_perimeter_m"], rel=1e-6
                )
        # Each ground wall is on the foundation of exactly one floor of its zone,
        # and a foundation's walls are as long as its floor's exposed perimeter.
        walls = {
            name: s
            for name, s in surfaces.items()
            if s["zone_name"] == split["zone"]
            and s["surface_type"] == "Wall"
            and s["outside_boundary_condition"] == "Foundation"
        }
        assert sorted(walls) == sorted(w for piece in split["pieces"] for w in piece["ground_walls"])
        for piece in split["pieces"]:
            assert all(
                walls[w]["outside_boundary_condition_object"] == piece["foundation"]
                for w in piece["ground_walls"]
            )
            if walls:
                length = sum(
                    max(
                        math.dist(a, c)
                        for a, c in zip(xy, xy[1:] + xy[:1])
                    )
                    for xy in (
                        [
                            (v["vertex_x_coordinate"], v["vertex_y_coordinate"])
                            for v in walls[w]["vertices"]
                        ]
                        for w in piece["ground_walls"]
                    )
                )
                assert length == pytest.approx(piece["exposed_perimeter_m"], abs=1e-6)
        assert bool(walls) == (split["exposed_perimeter_basis"] == "ground_wall_length")
    plan = footprint.polygon
    assignments = foundation["assignments"]
    assert sum(a["floor_area_m2"] for a in assignments) == pytest.approx(plan.area, abs=1e-6)
    assert sum(a["exposed_perimeter_m"] for a in assignments) == pytest.approx(
        plan.length, abs=1e-5
    )
    assert sum(a["geometric_exterior_perimeter_m"] for a in assignments) == pytest.approx(
        plan.length, abs=1e-5
    )
    assert len({a["foundation"] for a in assignments}) == len(assignments)


def test_exposed_perimeter_fraction_scales_every_piece(building, energyplus):
    b = building.updated(
        geometry=building.geometry.updated(
            parts=(building.geometry.parts[0].updated(footprint=FOOTPRINTS["courtyard"]()),)
        ),
        envelope=building.envelope.updated(
            foundation=FoundationSpec(exposed_perimeter_fraction=0.5)
        ),
    )
    _, report = EnergyPlusCompiler(energyplus).compile(b)
    (split,) = report.data["foundation"]["split_floors"]
    assert split["geometric_exterior_perimeter_m"] == pytest.approx(160)
    assert [piece["exposed_perimeter_m"] for piece in split["pieces"]] == pytest.approx([40, 40])


def ground_surface(zone, kind, points):
    return dict(
        zone_name=zone,
        surface_type=kind,
        construction_name="ground",
        outside_boundary_condition="Ground",
        number_of_vertices=len(points),
        vertices=[
            dict(vertex_x_coordinate=x, vertex_y_coordinate=y, vertex_z_coordinate=z)
            for x, y, z in points
        ],
    )


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("basement", [0, 2.5])
def test_two_component_zone_floor(building, basement, angle):
    """One zone over two separate slabs: each is a piece with its own exterior."""
    parts = [
        affinity.rotate(shape, angle, origin=(3, -7))
        for shape in (box(0, 0, 30, 20), box(40, 0, 50, 10))
    ]
    surfaces = {}
    for i, part in enumerate(parts):
        ring = list(part.exterior.coords)[:-1]
        surfaces[f"z_floor_{i}"] = ground_surface(
            "z", "Floor", [(x, y, -basement) for x, y in ring[::-1]]
        )
        if basement:
            for j, (a, c) in enumerate(zip(ring, ring[1:] + ring[:1])):
                surfaces[f"z_wall_{i}_{j}"] = ground_surface(
                    "z",
                    "Wall",
                    [(*a, 0), (*a, -basement), (*c, -basement), (*c, 0)],
                )
    model = {"BuildingSurface:Detailed": surfaces}
    report = apply_kiva(model, building.envelope, parts)
    (split,) = report["split_floors"]
    assert split["components"] == 2 and split["holes"] == 0
    pieces = [outline(surfaces[piece["floor"]]) for piece in split["pieces"]]
    assert_tiles(pieces, 700)
    # Both slabs are fully exterior, so the caps leave each its own perimeter.
    assert sorted(piece["exposed_perimeter_m"] for piece in split["pieces"]) == pytest.approx(
        [40, 100], abs=1e-6
    )
    assert split["unallocated_exposed_perimeter_m"] == pytest.approx(0, abs=1e-6)
    floors = [s for s in surfaces.values() if s["surface_type"] == "Floor"]
    assert len({s["outside_boundary_condition_object"] for s in floors}) == len(floors) == 2
    for piece, shape in zip(split["pieces"], pieces):
        walls = [surfaces[name] for name in piece["ground_walls"]]
        assert len(walls) == (4 if basement else 0)
        assert all(w["outside_boundary_condition_object"] == piece["foundation"] for w in walls)
        assert all(
            shape.exterior.distance(Point(v["vertex_x_coordinate"], v["vertex_y_coordinate"]))
            < 1e-6
            for w in walls
            for v in w["vertices"]
        )
    assert not any(s["outside_boundary_condition"] == "Ground" for s in surfaces.values())


def test_unsplit_floor_keeps_names_and_reports_no_split(building, energyplus):
    model, report = EnergyPlusCompiler(energyplus).compile(building)
    foundation = report.data["foundation"]
    assert foundation["split_floors"] == []
    assert [a["foundation"] for a in foundation["assignments"]] == ["main_main_0_kiva"]
    assert list(model["Foundation:Kiva"]) == ["main_main_0_kiva"]
    assert not any("split" in text for text in foundation["assumptions"])


@pytest.mark.energyplus
def test_annual_courtyard_matches_hole_free_reference(building, energyplus, tmp_path):
    """Annual Kiva run of a courtyard against a rectangle with the same A and P_exp.

    Both floors give Kiva the same two-dimensional model (A / P_exp = 5 m). The
    zones differ in shape, so interior long-wave exchange with the slab differs:
    hole-free footprints with equal A / P_exp are themselves up to 6 % apart in
    this fixture. The stated tolerance is 10 % of ground heat flow per floor area.
    """
    from epsm_core.runner import EnergyPlusRunner
    from epsm_core.settings import CompilerSettings, HourlyOutputRequest

    variable = "Surface Inside Face Conduction Heat Transfer Energy"
    runner = EnergyPlusRunner(
        energyplus,
        settings=CompilerSettings(hourly_outputs=(HourlyOutputRequest(name=variable),)),
    )
    short = 40 - math.sqrt(800)  # 800 m² with a 160 m perimeter, as the courtyard
    flows = {}
    for name, footprint in (
        ("courtyard", FOOTPRINTS["courtyard"]()),
        ("reference", Footprint.rectangle(80 - short, short)),
    ):
        b = building.updated(
            geometry=building.geometry.updated(
                parts=(building.geometry.parts[0].updated(footprint=footprint),),
                zoning=ZoningSpec(mode="per_storey"),
            )
        )
        result = runner.run(b, tmp_path / name)
        assert result.diagnostics["severe_count"] == 0
        assert all(message["approved"] for message in result.diagnostics["messages"])
        flows[name] = {
            key.split("::", 1)[1]: float(abs(values).sum()) / 3.6e6
            for key, values in result.hourly.items()
            if key.startswith(variable + "::MAIN_MAIN_0_") and key.split("_")[-2] == "FLOOR"
        }
        assert sum(flows[name].values()) == pytest.approx(
            result.scalars["annual_absolute_ground_transfer_kwh"]
        )
    first, second = flows["courtyard"].values()
    assert first == pytest.approx(second, rel=1e-6)  # equal pieces, equal Kiva models
    (reference,) = flows["reference"].values()
    assert first + second == pytest.approx(reference, rel=0.10)
