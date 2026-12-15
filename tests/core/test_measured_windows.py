"""Measured window polygons replace generated windows on their facade storeys."""

import json

import numpy as np
import pytest
from pydantic import ValidationError
from shapely.geometry import Polygon

from epsm_core import Building
from epsm_core.facades import _convex_pieces, _measured_openings
from epsm_core.pipeline import resolve_geometry
from epsm_core.specs import MeasuredWindow, OverhangSpec

ARCH = ((2, 0.9), (3.2, 0.9), (3.2, 2.0), (2.9, 2.3), (2.6, 2.4), (2.3, 2.3), (2, 2.0))
SOUTH = "main.r0.e0"  # 30 m long south facade of the shared fixture.


def with_windows(building, *windows, **facade):
    return building.updated(
        facade=building.facade.updated(measured_windows=tuple(windows), **facade)
    )


def panes(resolved, facade_id=SOUTH, storey=0):
    return [
        o for o in resolved.openings
        if o.metadata["facade_id"] == facade_id and o.metadata["storey"] == storey
    ]


def test_measured_windows_replace_generated_ones_on_their_storey_only(building):
    window = MeasuredWindow.rectangle(SOUTH, 0, start_m=4, sill_m=0.9, width_m=1.5,
                                      height_m=1.2, identifier="w1")
    resolved = resolve_geometry(with_windows(building, window))
    measured = panes(resolved)
    assert {o.metadata["pattern"] for o in measured} == {"measured"}
    assert sum(o.area for o in measured) == pytest.approx(1.8)
    assert measured[0].metadata["logical_window"] == "main.r0.e0_floor0_measured_w1"
    # Other storeys keep their generated WWR layout.
    assert {o.metadata["pattern"] for o in panes(resolved, storey=1)} != {"measured"}
    report = next(r for r in resolved.facades if r["facade_id"] == SOUTH and r["storey"] == 0)
    assert report["pattern"] == "measured" and report["requested_wwr"] is None
    assert report["window_area_m2"] == pytest.approx(1.8)


def test_arched_window_splits_into_three_and_four_vertex_panes(building):
    arch = MeasuredWindow(facade_id=SOUTH, storey=1, vertices=ARCH)
    resolved = resolve_geometry(with_windows(building, arch))
    measured = panes(resolved, storey=1)
    assert len(measured) > 1
    assert all(len(o.vertices) in (3, 4) for o in measured)
    assert sum(o.area for o in measured) == pytest.approx(arch.area_m2)
    assert len({o.parent for o in measured}) == 1
    # Panes lie in the wall plane (y = 0 on the south facade) and face outward.
    for o in measured:
        v = np.asarray(o.vertices)
        assert np.allclose(v[:, 1], v[0, 1])
        normal = np.cross(v[1] - v[0], v[2] - v[0])
        assert normal[1] < 0
    logical = measured[0].metadata["logical_vertices"]
    assert len(logical) == len(ARCH)


def test_convex_pieces_conserve_area_and_vertex_limits():
    for shape in (ARCH, ((0, 0), (4, 0), (4, 1), (1, 1), (1, 3), (0, 3)),
                  ((0, 0), (2, 0), (1, 1))):
        polygon = Polygon(shape)
        pieces = _convex_pieces(polygon)
        assert sum(p.area for p in pieces) == pytest.approx(polygon.area)
        assert all(len(p.exterior.coords) - 1 in (3, 4) for p in pieces)
        assert all(p.exterior.is_ccw for p in pieces)


def test_reveals_follow_polygon_edges_and_overhang_spans_the_window(building):
    arch = MeasuredWindow(facade_id=SOUTH, storey=1, vertices=ARCH, identifier="arch")
    spec = with_windows(building, arch, reveal_depth_m=0.15,
                        overhang=OverhangSpec(depth_m=0.5, offset_above_m=0.1))
    shades = resolve_geometry(spec).shading
    reveals = [s for s in shades if s["kind"] == "reveal" and s["parent"].endswith("_arch")]
    assert len(reveals) == len(ARCH)
    overhang = next(s for s in shades if s["kind"] == "overhang"
                    and s["parent"].endswith("_arch"))
    v = np.asarray(overhang["vertices"])
    assert np.ptp(v[:, 0]) == pytest.approx(1.2)
    assert v[:, 2].min() == pytest.approx(2.8 + 2.4 + 0.1)


def test_rectangle_spanning_a_thermal_split_is_shared_like_a_generated_window():
    from types import SimpleNamespace

    from shapely.geometry import box

    # Two thermal walls meeting at along = 4 m on one facade storey.
    faces = [SimpleNamespace(name=n, part_id="main", zone=n) for n in ("west", "east")]
    shapes = {"west": box(0, 0, 4, 2.8), "east": box(4, 0, 10, 2.8)}
    union = box(0, 0, 10, 2.8)

    def world(x, y):
        return [x, 0.0, y]

    window = MeasuredWindow.rectangle(SOUTH, 0, start_m=3, sill_m=0.9, width_m=2, height_m=1.2)
    measured, note = _measured_openings([window], SOUTH, 0, faces, shapes, union, world)
    assert {o.parent for o in measured} == {"west", "east"}
    assert sum(o.area for o in measured) == pytest.approx(2.4, abs=0.05)
    assert note is not None
    arch = MeasuredWindow(facade_id=SOUTH, storey=0,
                          vertices=tuple((x + 1.5, y) for x, y in ARCH))
    with pytest.raises(ValueError, match="crosses a thermal wall boundary"):
        _measured_openings([arch], SOUTH, 0, faces, shapes, union, world)


@pytest.mark.parametrize(
    ("vertices", "message"),
    [
        (((0, 0), (1, 1), (1, 0), (0, 1)), "simple polygon"),
        (((0, 0), (1, 0), (1, 0)), "distinct"),
        (((-1, 0), (1, 0), (1, 1)), "nonnegative"),
        (((0, 0), (1, 0), (1, 0.005)), "at least"),
    ],
)
def test_invalid_polygons_are_rejected(vertices, message):
    with pytest.raises(ValidationError, match=message):
        MeasuredWindow(facade_id=SOUTH, storey=0, vertices=vertices)


def test_references_overlaps_and_fit_are_checked(building):
    window = MeasuredWindow.rectangle(SOUTH, 0, start_m=4, sill_m=0.9, width_m=1.5,
                                      height_m=1.2)
    with pytest.raises(ValidationError, match="overlap"):
        building.facade.updated(measured_windows=(
            window, MeasuredWindow.rectangle(SOUTH, 0, start_m=5, sill_m=1, width_m=1,
                                             height_m=1)))
    with pytest.raises(ValidationError, match="unknown facade"):
        with_windows(building, window.updated(facade_id="main.r0.e9"))
    with pytest.raises(ValidationError, match="nonexistent storey"):
        with_windows(building, window.updated(storey=7))
    with pytest.raises(ValidationError, match="beyond the facade"):
        with_windows(building, MeasuredWindow.rectangle(SOUTH, 0, start_m=29.5, sill_m=1,
                                                        width_m=1, height_m=1))
    edge = MeasuredWindow.rectangle(SOUTH, 0, start_m=0, sill_m=1, width_m=1, height_m=1)
    with pytest.raises(ValueError, match="keep 0.01"):
        resolve_geometry(with_windows(building, edge))


def test_physical_building_keeps_measured_windows_in_snapshots():
    building = Building(preset="illustrative-reference")
    window = MeasuredWindow(facade_id=SOUTH, storey=0, vertices=ARCH, identifier="arch")
    building.facade = building.facade.updated(measured_windows=(window,))
    restored = Building.from_snapshot(building.snapshot())
    assert restored.facade.measured_windows == (window,)
    scene = building.scene()
    assert scene["schema"] == "epsm.scene/1"


def test_rc_readiness_reports_measured_windows_as_unsupported():
    building = Building(preset="illustrative-reference")
    building.facade = building.facade.updated(measured_windows=(
        MeasuredWindow(facade_id=SOUTH, storey=0, vertices=ARCH),))
    readiness = building.readiness(engine="epsm_rc")
    assert any("measured windows" in item for item in readiness.unsupported)


@pytest.mark.energyplus
def test_energyplus_accepts_measured_polygon_panes(building, energyplus, tmp_path):
    from epsm_core.runner import EnergyPlusRunner

    arch = MeasuredWindow(facade_id=SOUTH, storey=1, vertices=ARCH, identifier="arch")
    door = MeasuredWindow.rectangle(SOUTH, 0, start_m=5, sill_m=0.1, width_m=1, height_m=2.1)
    spec = with_windows(building, arch, door, reveal_depth_m=0.15,
                        overhang=OverhangSpec(depth_m=0.5))
    directory = tmp_path / "run"
    output = EnergyPlusRunner(energyplus).run(spec, directory)
    diagnostics = output.diagnostics
    assert output.scalars["space_heating_demand_kwh"] > 0
    assert diagnostics["severe_count"] == diagnostics["invalid_view_factor_count"] == 0
    assert all(m["approved"] for m in diagnostics["messages"])
    model = json.loads(next(directory.rglob("*.epJSON")).read_text())
    panes = {k: v for k, v in model["FenestrationSurface:Detailed"].items() if "measured" in k}
    assert {v["number_of_vertices"] for v in panes.values()} == {3, 4}


@pytest.mark.parametrize("attached", [False, True])
def test_physical_inventory_uses_measured_window_area(attached):
    from epsm_core import Footprint
    from epsm_core.specs import GeometrySpec
    from epsm_core.specs import BuildingPart

    building = Building(preset="illustrative-reference")
    if attached:
        # Touching parts take the resolved-geometry inventory path.
        building.geometry = GeometrySpec(parts=(
            BuildingPart(identifier="a", footprint=Footprint.rectangle(20, 12),
                         storey_elevations_m=(0, 2.8, 5.6)),
            BuildingPart(identifier="b", footprint=Footprint(
                exterior=((20, 0), (30, 0), (30, 12), (20, 12))),
                storey_elevations_m=(0, 2.8, 5.6)),
        ))
    facade_id = "a.r0.e0" if attached else SOUTH
    before = {e.identifier: e.area_m2 for e in building.elements}
    building.facade = building.facade.updated(measured_windows=(
        MeasuredWindow(facade_id=facade_id, storey=0, vertices=ARCH),))
    after = [e for e in building.elements
             if e.facade_id == facade_id and e.storey == 0]
    windows = [e for e in after if e.role.name == "WINDOW"]
    walls = [e for e in after if e.role.name == "EXT_WALL"]
    assert sum(e.area_m2 for e in windows) == pytest.approx(
        MeasuredWindow(facade_id=facade_id, storey=0, vertices=ARCH).area_m2)
    gross = sum(before[e.identifier] for e in (*windows, *walls) if e.identifier in before)
    assert sum(e.area_m2 for e in (*windows, *walls)) == pytest.approx(gross, rel=1e-9)
