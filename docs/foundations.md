# Foundation heat transfer and migration

New `EnvelopeSpec` objects use **Kiva** by default. The former constant 18°C
surface-temperature boundary is no longer implicit. This changes simulation
results and physical/run hashes; do not combine old and new results without
identifying their foundation method.

```python
from epsm_core.specs import FoundationSpec, GroundTemperatureSpec

# Default for a new envelope; measured site properties can replace these values.
foundation = FoundationSpec(
    soil_conductivity_w_mk=1.73,
    soil_density_kg_m3=1842,
    soil_specific_heat_j_kgk=419,
    deep_ground_boundary="ZeroFlux",
    deep_ground_depth_m=40,
)
updated = envelope.updated(foundation=foundation, ground_temperature=None)

# Reproduce the historical, uncalibrated 18°C boundary explicitly.
legacy = envelope.updated(ground_temperature=GroundTemperatureSpec())

# Or supply a documented January–December profile.
legacy = envelope.updated(ground_temperature=GroundTemperatureSpec(
    monthly_temperatures_c=(4, 4, 5, 7, 10, 13, 15, 16, 14, 11, 8, 5),
    source="illustrative only; replace with justified contact temperatures",
))
```

Old serialized envelopes containing `ground_temperature` and no `foundation`
retain prescribed temperatures on load. New serialization stores the explicit
method. Supplying both Kiva and monthly contact temperatures is an error.
Switching an existing legacy envelope to Kiva requires clearing its profile as
shown above. No unsupported geometry silently falls back to the old method.

## Soil, perimeter and footing assumptions

The default soil values are EnergyPlus 24.2 defaults, **not measurements**.
The deep boundary is explicitly zero flux at 40 m rather than EnergyPlus's
automatic groundwater estimate. `GroundWater` with an explicit depth is available
when supported by evidence; the depth must lie below the slab bottom. The far
field defaults to 40 m. Mesh settings, hourly solver timestep and surface
absorptivities are pinned in the compilation report.

The exposed perimeter is the intersection of each ground-zone slab boundary
with the boundary of the resolved building-footprint union. Matching allows a
10 nm tolerance for rotated collinear edges without moving surface vertices. Internal thermal-zone
edges therefore contribute zero. `exposed_perimeter_fraction` (default 1) scales
this exterior perimeter for a documented aggregate exposure assumption; it does
not model neighbouring soil or spatially locate shared contacts. Courtyard edges
are part of the footprint boundary and count as exposed perimeter.

Existing slab layers and below-grade basement-wall constructions are retained.
Kiva reads basement geometry from those surfaces. `wall_height_above_grade_m`
and `wall_depth_below_slab_m` default to zero. No additional footing block is
created by default, and EnergyPlus supplies its default foundation wall for slab
cases. To add a footing block, supply `footing_material`; `footing_width_m` and
`footing_depth_m` default to 0.3 m and become active only with that material.
`footing_wall` accepts an optional `ConstructionSpec` for a separately documented
below-slab wall. These extra footing inputs are separate from existing envelope
assemblies and are not inferred from energy residuals.

## Geometry and diagnostics

Slab, heated/unheated basement, concave simple footprints and supported zone
layouts use the same conditioned areas, zone volumes, loads and infiltration as
before. Redundant collinear vertices are removed with a 1 nm simplification tolerance,
retaining original coordinates and checking area conservation within 1e-6 m².
Compatible coplanar floor triangles are merged into a single downward
floor polygon per ground zone. Kiva floors retain normal, closure and volume
checks; their complete polygon is allowed to be concave. Other horizontal
receivers retain convex tessellation requirements.

A ground zone with differing floor constructions or elevations, or with
overlapping floor faces, is rejected clearly. Explicit prescribed-temperature
mode remains available for these geometries. Foundation assumptions, assignments,
merged faces, split floors, settings and exposed lengths appear in
`report.data["foundation"]` and runner `diagnostics.json`. `ground_temperature`
is null in Kiva reports.

## One-year runs and Kiva ground warm-up

Core runs EnergyPlus for one year. Kiva's ground has not reached a steady
yearly cycle by the end of that year: with Core's domain (zero flux at 40 m,
40 m far field) the deep soil takes decades to settle. EnergyPlus 24.2 has no
Kiva initialisation inputs that would fix this, so the run length is the only
lever. The result is a small, known bias that Core keeps on purpose.

On eight reference houses (Göteborg, Kiruna, Malmö and Stockholm, 1 to 6
storeys, 80 to 480 m² slabs), compared with year 30 of a 30-year run:

- floor heat loss in year 1 is 2 to 22 % higher than settled;
- annual heating in year 1 is −0.1 to +6.7 % higher than settled, mean +2.9 %;
- the error grows with slab size and shrinks with more storeys, and it depends
  on climate, so it does not cancel between buildings or locations;
- a 2-year run roughly halves it and a 3-year run cuts it to about a third.

Core keeps one-year runs and documents the bias (decided 15 December 2026,
[epsm_core#194](https://github.com/SB-Chalmers/epsm_core/issues/194)).
Treat Kiva floor losses, and heating for large single-storey slabs, as a few
per cent high. RC's ISO 13370 ground model is matched to these one-year results.

## Courtyards and multi-part zone floors

EnergyPlus cannot take a floor surface with a hole, and each floor surface of a
zone must reference a different `Foundation:Kiva` object. When a zone's merged
ground floor has a courtyard hole or several disconnected components, Core
therefore splits it into hole-free pieces. This happens for a courtyard footprint
with per-storey or whole-building zoning, for the core ring that perimeter/core
zoning leaves around a courtyard, and for the basement below such a footprint.
A zone floor that is already one hole-free polygon is not touched, and its
compiled model is unchanged.

- **Cut.** Each disconnected component is a piece. A component with a hole is cut
  by a straight line through the centroid of its largest hole, parallel to the
  long side of the component's minimum rotated rectangle; this repeats until no
  piece has a hole. If that cut leaves a degenerate piece, the short side is
  tried before the floor is rejected. Existing vertices keep their coordinates,
  and a cut adds vertices only where it crosses the floor boundary. Pieces keep
  the downward normal and elevation, and their areas sum to the floor area within
  1e-6 m², so zone area and volume are unchanged.
- **Objects.** Piece `i` of zone `Z` is the floor `Z_kiva_floor_i` on foundation
  `Z_kiva_i`, with its own `SurfaceProperty:ExposedFoundationPerimeter`. The
  foundation fields are the same as for an unsplit floor. The tessellated faces
  the pieces replace are listed in `merged_ground_faces`.
- **Exposed perimeter without ground walls.** The zone's exposed perimeter, which
  already includes courtyard edges and `exposed_perimeter_fraction`, is shared in
  proportion to area: `P_i = P_zone · A_i / A_zone`. Kiva reduces a floor to a
  two-dimensional model of width `A / P_exp`, so every piece gets the model the
  unsplit floor would have had. Cut edges are internal and never exposed. A share
  is capped at the piece's own serialized perimeter and the excess goes to the
  other pieces by area. Two separate, fully exterior slabs in one zone therefore
  each end up with their own perimeter. Any length no piece can take is reported
  as `unallocated_exposed_perimeter_m`.
- **Exposed perimeter with ground walls.** EnergyPlus weights each basement wall
  by its length over the exposed perimeter of the floor on the same foundation,
  and it rejects walls that are longer than that perimeter. Each ground wall
  therefore references the foundation of the piece it borders, and a piece is
  exposed along exactly those walls. A wall that crosses a cut stays whole and
  goes to the bordering piece that is furthest below its area share. For a
  centred courtyard this gives every piece the zone's `A / P_exp`; an off-centre
  courtyard gives each piece the ratio of its own edges. This applies when the
  zone's wall lengths agree with its exposed perimeter within 1 mm, the same
  condition as for an unsplit basement floor.

`report.data["foundation"]["split_floors"]` has one entry per split zone: the
zone, the original zone floor and the faces it replaced, hole and component
counts, the zone's area and perimeters, the basis used
(`floor_area` or `ground_wall_length`) and, for each piece, its floor, foundation,
area, exposed perimeter and ground walls. The list is empty when nothing was
split. Each piece also has its own row in `assignments`.

The workflow's historical pilot explicitly retains its original temperature
boundary; diagnostic Kiva variants now select the Core specification. Source
hashes invalidate reuse across compiler changes. No cohort recalibration or
clustering is part of this migration.

Reference: [EnergyPlus 24.2 Kiva inputs](https://bigladdersoftware.com/epx/docs/24-2/input-output-reference/group-advanced-surface-concepts.html#foundationkiva).

## Verification performed on 1 October 2026

- Core suite: **554 passed**, 9 skipped (including the opt-in smoke cases).
- Foundation suite with smoke enabled: **25 passed**, including seven annual
  EnergyPlus 24.2 cases: slab, heated basement, unheated basement, perimeter/core,
  apartments, rotated apartments and concave footprint. No foundation warnings.
- Workflow regression tests: **37 passed**; four existing Shapely warnings.
- A pinned real-building prototype comparison retained identical envelope
  materials, infiltration, ventilation and Kiva soil settings. Annual heating
  differed by only **0.0000021 kWh out of 342,870 kWh**, due to perimeter matching
  precision. Compiler provenance matches the final source for all seven smoke runs.

Receipts, models, engine diagnostics and comparisons are preserved under
`output/kiva-default-smoke-final-2026-10-01`,
`output/kiva-prototype-equivalence-final-2026-10-01`, and
`output/kiva-default-validation-2026-10-01.json`.
The cohort has not been rerun or recalibrated as part of this migration.

## Courtyard verification on 1 December 2026

- Offline: pieces tile the floor, are hole-free and keep existing vertices for
  centred, off-centre and diamond courtyards, two courtyards, two components and
  a courtyard plus a component at 0°, 37° and 181°.
- With EnergyPlus 24.2 installed: preflight and compile pass for a courtyard and
  an H with a courtyard under per-storey, whole-building and perimeter/core
  zoning, slab and basement, at 0°, 37° and 181° (36 cases). Every piece has its
  own foundation, the pieces' exposed perimeters sum to the zone's, and each
  piece's `A / P_exp` equals the zone's.
- 74 hole-free cases (rectangle and L shape across four zoning modes, three
  basement types and three rotations, plus the office and school fixtures)
  compile to the same epJSON as before the change.
- Annual smoke (`energyplus` marker): a 30 m × 30 m slab with a 10 m × 10 m
  courtyard completes with no warnings. Both pieces report the same Kiva mesh and
  the same annual heat flow. Ground heat flow per floor area is 5.9 % above a
  hole-free 68.3 m × 11.7 m rectangle with the same area and exposed perimeter;
  the test allows 10 %. The Kiva models are identical, and the difference comes
  from interior long-wave exchange in zones of different shape: hole-free
  footprints with the same `A / P_exp` differ by up to 6 % among themselves in
  the same fixture.
