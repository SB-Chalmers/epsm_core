"""EnergyPlus 1 cm enclosure replay names zones the engine would call open (#93)."""

import gzip
from pathlib import Path

import numpy as np
import pytest

from epsm_core.pipeline import resolve_geometry
from epsm_core.specs import BuildingSpec
from epsm_core.surface_checks import engine_open_edges, validate_engine_enclosure

FAILURES = Path(__file__).parent / "fixtures" / "failures"


def box(width=1.0):
    """Closed unit-height box with outward CCW faces."""
    w = width
    return [
        ("floor", np.array([[0, 0, 0], [0, 1, 0], [w, 1, 0], [w, 0, 0]], float)),
        ("roof", np.array([[0, 0, 1], [w, 0, 1], [w, 1, 1], [0, 1, 1]], float)),
        ("s", np.array([[0, 0, 0], [w, 0, 0], [w, 0, 1], [0, 0, 1]], float)),
        ("e", np.array([[w, 0, 0], [w, 1, 0], [w, 1, 1], [w, 0, 1]], float)),
        ("n", np.array([[w, 1, 0], [0, 1, 0], [0, 1, 1], [w, 1, 1]], float)),
        ("w", np.array([[0, 1, 0], [0, 0, 0], [0, 0, 1], [0, 1, 1]], float)),
    ]


def model(faces, zone="z"):
    return {
        "BuildingSurface:Detailed": {
            name: dict(
                zone_name=zone,
                vertices=[
                    dict(vertex_x_coordinate=x, vertex_y_coordinate=y, vertex_z_coordinate=z)
                    for x, y, z in v
                ],
            )
            for name, v in faces
        }
    }


def graph_model(graph):
    return {
        "BuildingSurface:Detailed": {
            f.name: model([(f.name, f.vertices)], f.zone)["BuildingSurface:Detailed"][f.name]
            for f in graph.surfaces
        }
    }


def case(name):
    return BuildingSpec.model_validate_json(gzip.decompress((FAILURES / name).read_bytes()))


def test_closed_box_and_engine_inserted_t_junction_pass():
    assert engine_open_edges(box()) == []
    # A vertex on the roof's south edge is a T junction the engine inserts itself.
    faces = box()
    faces[2] = ("s1", np.array([[0, 0, 0], [0.5, 0, 0], [0.5, 0, 1], [0, 0, 1]], float))
    faces.insert(3, ("s2", np.array([[0.5, 0, 0], [1, 0, 0], [1, 0, 1], [0.5, 0, 1]], float)))
    assert engine_open_edges(faces) == []
    assert validate_engine_enclosure(model(faces))["zone_count"] == 1


def test_short_edge_within_one_centimetre_per_axis_is_open_to_engine():
    # A 12.7 mm notch passes the 1 cm Euclidean edge check, but both plan offsets are
    # below 1 cm, so EnergyPlus merges its end points and the zone opens.
    d = 0.009
    floor = np.array([[0, 0, 0], [0, 1, 0], [1, 1, 0], [1 + d, d, 0], [1, 0, 0]], float)
    roof = floor[::-1] + [0, 0, 1]
    walls = [
        (f"wall_{i}", np.array([a, b, b + [0, 0, 1], a + [0, 0, 1]]))
        for i, (a, b) in enumerate(zip(floor[::-1], np.roll(floor[::-1], -1, axis=0)))
    ]
    faces = [("floor", floor), ("roof", roof), *walls]
    assert np.linalg.norm(floor[3] - floor[2]) > 0.010001
    assert engine_open_edges(faces)
    with pytest.raises(ValueError, match="1 zone\\(s\\) not closed .* z: "):
        validate_engine_enclosure(model(faces))


def test_open_zone_case_fails_at_compile_time_with_named_edge():
    graph = resolve_geometry(case("open-zone.json.gz"), panelize=True).graph
    with pytest.raises(ValueError) as error:
        validate_engine_enclosure(graph_model(graph))
    message = str(error.value)
    # EnergyPlus 24.2 reported "2 zones are not fully enclosed" for this case.
    assert message.startswith("2 zone(s) not closed")
    assert "part_0_main_0:" in message and "part_0_main_1:" in message
    assert "[0.0, 10.965, 4.475]" in message


@pytest.mark.parametrize(
    "name", ["open-attic-view-factors.json.gz", "sliver-attic-wall.json.gz"]
)
def test_engine_closed_cases_pass(name):
    graph = resolve_geometry(case(name), panelize=True).graph
    assert validate_engine_enclosure(graph_model(graph))["zone_count"] == len(graph.zones)
