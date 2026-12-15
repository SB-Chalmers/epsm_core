# A staged renovation of one house

This page follows one house from its outline to a two-step renovation plan. It uses
the features added in Core 0.12: facade and wall offsets, roof boards on a flat roof,
the floor over a heated basement, existing equipment in the material inventory and
dated renovation steps. Each step links to the page that covers it in full.

The code runs in the test suite (`tests/core/test_staged_renovation_doc.py`), so it
stays correct as the package changes. It needs `epsm_data` for the constructions and
the renovation catalogue, but not EnergyPlus.

## 1. Describe the house

The outline is 12 m × 9 m, traced from the roof edge, with two storeys over a heated
basement and a flat roof.

```python
from epsm_data import Catalogue, RenovationCatalogue
from epsm_data.domain.enums import BuildingElement as Role

from epsm_core import Building, Footprint
from epsm_core.measures import apply_candidates, with_existing_equipment
from epsm_core.specs import GeometrySpec, RoofSpec

library = Catalogue.load()
renovations = RenovationCatalogue.load(library)

geometry = GeometrySpec.from_footprint(
    Footprint.rectangle(12, 9),
    storeys=2,
    storey_height_m=2.8,
    roof=RoofSpec(shape="flat"),
    basement_depth_m=2.4,
    basement_conditioned=True,
    facade_offset_m=0.05,
    wall_offset_m=0.15,
)
house = Building(
    preset="illustrative-reference",
    construction_set=library.get("mf_se02", state="existing").construction_set,
    geometry=geometry,
)
```

`preset="illustrative-reference"` fills in named demonstration inputs, such as
operation and HVAC, that a real study replaces with its own. The constructions come
from Data's `mf_se02` archetype in its existing state.

## 2. Offsets: facades inside a roof-edge outline

A roof-edge outline is larger than the walls. `facade_offset_m` places the outer face
of the facade 5 cm inside it, and `wall_offset_m` moves the thermal plane another
15 cm in, to the middle of the wall. The supplied outline stays as it is. Floor areas,
volumes, the thermal model and the inventory use the inset footprint:

```python
inset = geometry.footprints[0]
print(round(inset.area_m2, 2))  # (12 - 0.4) × (9 - 0.4)
assert round(inset.area_m2, 2) == 99.76
assert round(geometry.conditioned_floor_area_m2, 2) == round(3 * 99.76, 2)
```

The conditioned floor area counts the basement and both storeys. Edges against
another part or a party wall do not move. See
[facade and wall offsets](geometry.md#facade-and-wall-offsets).

## 3. The floor over a heated basement

The basement is heated, so the floor at ground level separates two heated storeys.
It is an intermediate floor with an internal boundary, not a second ground slab. The
only element in contact with the soil is the basement floor:

```python
floor = next(e for e in house.elements if e.identifier == "main.ground_floor")
assert floor.role == Role.INTERMEDIATE_FLOOR and floor.boundary == "Internal"
slab = [e.identifier for e in house.elements if e.role == Role.GROUND_FLOOR]
assert slab == ["main.basement_floor"]
```

Over an unheated basement the same floor is the insulated cellar ceiling
(`GROUND_FLOOR`, internal boundary). Before Core 0.12 a heated basement also got that
role. Energy results and inventories for heated basements therefore differ from
earlier versions. See [roofs and basements](roofs-and-basements.md).

## 4. The equipment the house already has

A renovation that replaces a heat generator or ventilation unit should show the old
one leaving the building. Record what is there before the first step:

```python
found = with_existing_equipment(house, renovations, design_outdoor_temperature_c=-16)
for item in found.installations:
    print(item.family, round(item.quantity, 1), item.unit)
assert {item.family for item in found.installations} == {"heat_generator", "ahu"}
```

The heat generator comes from the heating carrier (a district-heating substation
here), sized in kW from the design heat load at −16 °C. Without
`design_outdoor_temperature_c` it is left out, and the reason is logged. The
ventilation unit comes from the airflow topology. Each piece appears in the material
inventory under its product family:

```python
rows = [q for q in found.quantities() if q.kind == "installation"]
assert {q.role for q in rows} == {"heat_generator", "ahu"}
```

## 5. Two dated steps

In 2027 the flat roof gets 150 mm stone-wool roof boards. In 2032 an air-to-water heat
pump replaces the district-heating substation.

```python
roof_done = apply_candidates(
    found, renovations.get("insulate_roof.roof_stone_wool_board_150"), year=2027)
plan = apply_candidates(
    roof_done, renovations.get("install_heat_pump.air_water"),
    design_outdoor_temperature_c=-16, year=2032)

for stage in plan.stages:
    flows = stage.material_flows
    removed = sorted({q.role for q in flows.removed})
    print(stage.year, len(flows.installed), "installed, removed:", removed)

assert [stage.year for stage in plan.stages] == [2027, 2032]
assert {q.role for q in plan.stages[1].material_flows.removed} == {"heat_generator"}
```

Roof boards are a layer addition on the `ROOF` of compact roofs, and a flat roof is
compact, so they renovate its top boundary. Each stage is a building state from the
start of its year. Either every step has a year or none does, and years never go
down. The heat-pump step removes the existing generator, so LCA sees it leave in
2032. See [dated renovation steps](physical-building.md#dated-renovation-steps).

## 6. Next steps

`print(plan)` suggests the next call. `plan.check(engine)` reports whether an engine
can run the final state, and `plan.run(weather=...)` runs it. Each stage's `after`
snapshot can be run the same way to compare the states. epsm_lca reads the stages
and their years for staged LCA and LCC.

```python
print(plan)
assert plan.check("energyplus").ready
```
