from epsm_core.model_size import model_size


def _square(x0, y0, side, z=0.0):
    corners = [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side)]
    return [
        dict(vertex_x_coordinate=x, vertex_y_coordinate=y, vertex_z_coordinate=z)
        for x, y in corners
    ]


def test_model_size_counts_cost_drivers():
    model = {
        "Zone": {"a": {}, "b": {}},
        "BuildingSurface:Detailed": {
            "floor": {"outside_boundary_condition": "Foundation", "vertices": _square(0, 0, 10)},
            "wall": {"outside_boundary_condition": "Outdoors", "vertices": _square(0, 0, 1)},
        },
        "FenestrationSurface:Detailed": {"w": {}},
        "Shading:Site:Detailed": {"n": {"vertices": _square(20, 0, 5)}},
        "Shading:Building:Detailed": {"o": {"vertices": _square(0, 0, 1)[:3]}},
        "Foundation:Kiva": {"f": {}},
    }
    assert model_size(model) == dict(
        zones=2,
        heat_transfer_surfaces=2,
        fenestration_surfaces=1,
        shading_surfaces=2,
        shading_vertices=7,
        kiva_foundations=1,
        kiva_floor_surfaces=1,
        kiva_floor_area_m2=100.0,
    )


def test_model_size_of_empty_model_is_zero():
    assert set(model_size({}).values()) == {0}
