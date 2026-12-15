# Geometry feature contract

EPSM creates procedural energy-model geometry from metric footprints, known heights and explicit assumptions. It targets national UBEM workflows; it does not reconstruct detailed interior plans.

| Capability | Status and limits |
| --- | --- |
| Footprints | Valid concave polygons, courtyard holes and disconnected components |
| Massing | Nonoverlapping plan-area parts with unequal heights; all parts begin at uniform grade |
| Storeys | Explicit elevations, or a storey count and height; physical intermediate slabs |
| Basement | Full-footprint basement, conditioned or unconditioned; explicit boundary constructions |
| Windows | Scaled openings; repeated openings from WWR or dimensions; facade/storey overrides; measured window polygons |
| Attached shading | Reveal fins, window or continuous overhangs, open balconies and screens |
| Roof | Flat, mono-pitch, gable and hip; pitched roofs use cold or conditioned attics |
| Whole-building zoning | One zone per connected compatible volume |
| Per-storey zoning | Default; separate part/storey zones |
| Perimeter/core zoning | Exposed-facade strips plus remaining cores; explicit configurable depth |
| Apartment zoning | Experimental bounded residential generator; explicit error/fallback policy |
| Custom context | Neighbour footprints, heights and base elevations; shading only |
| Synthetic context | Rural, low-rise dense and high-rise dense illustrative scenarios |
| Inspection | Facade catalog and geometry-only preview, independent of EnergyPlus |

Supplied floorplans, BIM import, terrain steps, arbitrary overlapping solids, partial foundations, intersecting roof unions, dormers, enclosed balconies and vegetation are outside this release. Touching parts with pitched roofs remain unsupported; combine compatible footprints upstream or use separated parts.

## Footprints and facade identity

Input coordinates must already be metric. `source_crs` records their source; it does not reproject them. `facade_offset_m` and `wall_offset_m` move the facades inward from the supplied outline; see [facade and wall offsets](#facade-and-wall-offsets). Preparation is explicit through `prepare_geometry`; construction does not silently repair or replace the outline. Holes and disconnected components are preserved.

### Parametric footprints

For typical plan shapes, `Footprint` has constructors that build and validate the polygon. All are axis-aligned and anchored at (0, 0), with `length_m` along X and `width_m` along Y:

| Constructor | Shape |
| --- | --- |
| `rectangle(length_m, width_m)` | Rectangle |
| `l_shape(length_m, width_m, cut_length_m, cut_width_m)` | Rectangle with its +X/+Y corner cut away |
| `u_shape(length_m, width_m, notch_length_m, notch_depth_m)` | Centred notch opening toward +Y |
| `t_shape(length_m, width_m, stem_width_m, crossbar_depth_m)` | Upright T: full-length crossbar along +Y, centred stem below |
| `h_shape(length_m, width_m, wing_width_m, bridge_depth_m)` | Full-width wings at both X ends, bridge centred in Y |
| `courtyard(length_m, width_m, courtyard_length_m, courtyard_width_m)` | Rectangle with one centred rectangular hole |

Every constructor except `rectangle` raises `ValueError` naming the dimension at fault when a value is not a finite positive number or the inner section does not fit strictly inside the outer rectangle.

They also take a keyword `min_section_m` (default 1.0 m). Every built section, cut, notch and courtyard opening must be at least that wide, so a footprint cannot have sliver wings or walls that later produce tiny facets and degenerate zones:

| Constructor | Sections checked |
| --- | --- |
| `l_shape` | the cut (`cut_length_m`, `cut_width_m`) and both wings (`length_m − cut_length_m`, `width_m − cut_width_m`) |
| `u_shape` | the notch (`notch_length_m`, `notch_depth_m`), each side wing (`(length_m − notch_length_m) / 2`) and the base (`width_m − notch_depth_m`) |
| `t_shape` | `stem_width_m`, `crossbar_depth_m`, the stem length (`width_m − crossbar_depth_m`) and each overhang (`(length_m − stem_width_m) / 2`) |
| `h_shape` | `wing_width_m`, `bridge_depth_m`, the bridge span (`length_m − 2·wing_width_m`) and each recess (`(width_m − bridge_depth_m) / 2`) |
| `courtyard` | the courtyard (`courtyard_length_m`, `courtyard_width_m`) and the walls around it (`(length_m − courtyard_length_m) / 2`, `(width_m − courtyard_width_m) / 2`) |

A section exactly at the limit passes. The error names the section, its value and the limit, for example `U shape side wing ((length_m - notch_length_m) / 2) is 0.001 m, thinner than min_section_m (1 m)`. Pass a smaller value to allow thinner sections, or `min_section_m=0` to require only that each section is positive.

Rotate the scene with `orientation_deg`; for other outlines, pass rings to `Footprint(exterior=..., holes=...)`. Those are not checked for section thickness.

`geometry.facades()` returns original facade IDs, endpoints, lengths, outward azimuths and storeys. IDs follow canonical part/ring/edge identities. Use those IDs in `FacadeOverride` and `BalconySpec`; unknown IDs or storeys are rejected. The catalog describes original part boundaries; shared/party surfaces receive no external windows.

`orientation_deg` rotates the complete scene clockwise, including context. Geographic district inputs already carry their orientation and therefore use zero additional rotation.

### Facade and wall offsets

Two `GeometrySpec` fields move the facades inward from the supplied outline:

| Field | Meaning |
| --- | --- |
| `facade_offset_m` | How far the outer face of the facade lies inside the outline. Use it for roof-edge outlines (`outline_kind="roof_edge_proxy"`), where the eaves overhang the walls. |
| `wall_offset_m` | A further inward move from the outer face to the plane the thermal model uses, for example half the wall thickness to model at wall centre lines. |

Both default to 0 and are applied together as one inset of `facade_offset_m + wall_offset_m`. Each exposed edge moves parallel to itself and its neighbours are re-intersected, so every ring keeps its vertices in the same order and every facade keeps its ID: overrides, balconies and measured windows still apply. `geometry.footprints`, `geometry.facades()`, floor areas, volumes, the thermal model and the physical inventory all use the inset footprints; `part.footprint` stays the supplied outline.

Edges that touch another part of the same building, and edges with a party wall, do not move, so contacts stay closed. Core rejects, naming the part and facade, an inset that would collapse or reverse an edge, make the footprint invalid, or move two collinear neighbouring edges by different amounts (split a facade where it meets another part only partly). The amounts used and the facades kept in place are in the footprint report under `offsets`. Zero offsets are not written when a geometry is serialised, so existing geometry keeps its JSON and hashes.

### Footprints from GIS files and OpenStreetMap

`epsm_core.gis` reads real footprints and puts them in a metric projected CRS. It needs the `gis` extra (`pip install "epsm_core[gis]"`, which adds `pyproj` and `pyogrio`).

| Reader | Source |
| --- | --- |
| `footprints_from_geojson(source)` / `footprint_from_geojson(source, feature=0)` | GeoJSON file or mapping: FeatureCollection, Feature, Polygon or MultiPolygon |
| `footprints_from_file(path, layer=None)` | Shapefile, GeoPackage or any other vector file GDAL reads |
| `footprint_from_osm(way_id=..., relation_id=..., url=...)` | One OpenStreetMap building, fetched through the Overpass API |
| `footprint_from_overpass(data, way_id=..., relation_id=...)` | A saved Overpass JSON response, offline |

Each returns `GisFootprint` objects with the `polygon`, its metric `crs`, the `source_crs`, a `source` label such as `osm:way/90851303` and the source `properties` (OSM tags or attribute columns). Coordinates are not shifted to a local origin, so footprints read together stay in one frame and can be used as neighbours or party-wall partners. Lon/lat input goes to the UTM zone that contains it; pass `target_crs="EPSG:3006"` for SWEREF99 TM. Metric projected input is kept as it is. Holes and multipart footprints are kept, and OSM multipolygon relations are assembled from their outer and inner ways, including outer rings split over several ways.

`footprint.geometry(storeys=..., storey_height_m=..., **options)` extrudes it into a `GeometrySpec` with `source_crs` set to the footprint's CRS. Without explicit values, the storey count comes from `building:levels`, `levels`, `floors`, `num_floors` or `storeys`, and the storey height from `storey_height_m`, `floor_height_m` or `floor_height`, or from `height`, `building:height` or `height_m` divided by the storey count. Nothing is filled in: if a value is missing, the call raises and asks for it. `footprint.height_evidence()` shows which values were chosen and from which property. Parts get `height_status="inferred"` when both values came from the source and `"assumed"` when the caller supplied one.

```python
from epsm_core.gis import footprint_from_osm, footprints_from_geojson

building = footprint_from_osm(url="https://www.openstreetmap.org/way/90851303", target_crs="EPSG:3006")
geometry = building.geometry(storey_height_m=2.8)   # storeys from building:levels

block = footprints_from_geojson("block.geojson", target_crs="EPSG:3006")
geometries = [f.geometry(storeys=4, storey_height_m=3) for f in block]
```

The OSM reader sends one request to `https://overpass-api.de/api/interpreter` with a 30 s timeout and writes nothing. Save the Overpass response and use `footprint_from_overpass` to repeat an import offline. This code moved here from `epsm_rc.gis_footprint`, which will deprecate its copy.

## Windows and attached shading

`WindowLayoutSpec(mode="scaled")` places one area-scaled opening per contiguous rectangular exposure run. If scaling would make either opening edge shorter than the safe EnergyPlus limit, Core leaves that run opaque and records the reason alongside its requested and applied WWR. `mode="wwr"` solves repeated openings at the requested WWR. `mode="dimensions"` accepts window width, height and centre spacing; achieved WWR becomes an output. Infeasible requests in those explicit layout modes raise an error.

Facade defaults apply first, then facade-wide overrides, then storey-specific overrides. Overrides support WWR, layout, glazing properties, reveal depth and overhangs. Advanced low/mid/high pattern controls are modelling assumptions, not descriptions inferred from building age or location.

Logical window placement is independent of thermal zoning. A window crossing a thermal boundary is represented by multiple EnergyPlus panes; reports distinguish logical window and pane counts. Reveals and overhangs follow the logical opening, avoiding new shade edges at thermal cuts.

`reveal_depth_m` represents recess shading using outward fins around coplanar glazing. It does not model frame conduction or change the supplied window U-value. Balconies are opaque open shading surfaces; their junction thermal bridges and enclosed volumes are not modelled. Keep `solar_shading_factor=1` unless it represents an additional effect beyond explicit geometry.

### Measured windows

When the openings of a facade storey have been surveyed, give them as `FacadeSpec.measured_windows` instead of a WWR. Each `MeasuredWindow` names its `facade_id` and zero-based `storey`, and gives its outline as `(along_m, height_m)` points: distance along the facade from its start point (as in `geometry.facades()`) and height above that storey's floor.

```python
from epsm_core.specs import MeasuredWindow

arched = MeasuredWindow(
    facade_id="main.r0.e0", storey=1, identifier="stair",
    vertices=((2, 0.9), (3.2, 0.9), (3.2, 2.0), (2.6, 2.4), (2, 2.0)),
)
door = MeasuredWindow.rectangle("main.r0.e0", 0, start_m=5, sill_m=0.1, width_m=1.0, height_m=2.1)
building.facade = building.facade.updated(measured_windows=(arched, door))
```

- Measured windows replace generated ones on their facade storey. Other storeys and facades keep the WWR layout; set an override with `wwr=0` for a storey with no windows.
- Any simple polygon works. EnergyPlus windows have three or four vertices, so other shapes are split into triangles and convex quadrilaterals (as honeybee-energy does for apertures with more than four vertices). The panes share one logical window, and their areas add up to the polygon's.
- A window must lie inside the exposed wall and keep 0.01 m from its edges. A rectangle may cross a thermal split, like a generated window; a non-rectangular window must stay within one thermal wall.
- Glazing, reveals and overhangs follow the facade and storey settings. Reveals run along every edge of the polygon, and an overhang spans its full width above the highest point.
- Polygons must not overlap on a storey, and identifiers must be unique within a facade. Unknown facades or storeys, and windows that extend past the facade length or storey height, are rejected when the building is validated.
- epsm_rc does not read measured windows yet, so `Building.readiness(engine="epsm_rc")` lists them as unsupported.

![Resolved roof shells and facade details illustrating scaled and repeated openings, reveal fins, overhangs and open balconies.](figures/roof-and-facade.svg)

*Rendered from current resolved geometry. Pitched roof shells sit above horizontal occupied ceilings. The detail views show the actual shading representation, including coplanar glazing and outward reveal fins; they do not imply recessed thermal window planes.*

## Roofs and thermal zoning

`RoofSpec` owns shape, pitch, direction, topology and flat-attic height. Flat roofs default to `topology="compact"`; use `topology="cold_attic"` for an unconditioned buffer. Pitched shapes resolve to cold-attic topology. Default pitches are 10° mono-pitch and 30° gable/hip. `attic_height_m` controls flat attics; pitched heights follow the footprint and slope. The occupied ceiling remains horizontal. Envelope constructions separately describe the top-floor boundary and exterior weather shell. Attics have no inferred ventilation.

Perimeter/core zoning defaults to a **4.5 m depth**. This is an illustrative choice, not a calibrated universal value. Perimeter strips follow exposed outer and courtyard facades. Shared ownership seams and reviewed party walls do not seed strips. Overlaps are allocated by inward perpendicular facade distance; remaining connected regions form cores. Narrow floorplates can have no core.

Height bands establish exposure; zones remain aligned to actual storeys. A facade exposed for part of a storey creates a full-storey perimeter region, while thermal surfaces preserve the actual neighbour height. Virtual zoning boundaries add no material mass. Area, volume, slabs and total prescribed loads are preserved. Unconditioned attics and basements retain their own zoning.

![Actual floor partitions for rectangles, courtyards and touching unequal-height wings, comparing per-storey with perimeter/core zoning.](figures/geometry-zoning.svg)

*Plans use the actual emitted floor surfaces at grade, with 4.5 m perimeter depth. Courtyard walls seed perimeter strips; the shared wing seam does not. Colours distinguish thermal regions, not different constructions.*

![Unequal-height wing geometry with different lower and upper-storey perimeter regions as the shared wall becomes exposed above the lower roof.](figures/geometry-height-exposure.svg)

*The lower wing ends at 6 m. Above its roof, the taller part's newly exposed facade participates in perimeter zoning. Storey elevations and physical slabs stay unchanged.*

Workload guards allow up to 512 exposed facade segments, 20,000 overlapping strip pairs and 4,096 thermal cells. Reflex mitres longer than five times the requested depth fail explicitly.

Procedural zoning fails explicitly by default. `ZoningSpec(mode="perimeter_core", on_failure="per_storey")` permits substitution for a whole building. Compilation and result diagnostics record requested/effective modes and the reason. Exclude substituted results when comparing the requested detail. The same policy applies to experimental apartment generation.

Apartment generation requires explicit residential use and dwelling/common partition constructions. It can add circulation, stair voids and common-space operations; it is a different modelling package from virtual perimeter subdivision. Type mix targets are soft, while footprint coverage and valid physical boundaries remain mandatory.

## Surrounding buildings

`ContextSpec` stores resolved neighbours; procedural helpers generate those objects before compilation. Custom neighbours can occupy courtyard holes, but positive-area overlapping footprints are rejected. Boundary contact is allowed and does not itself establish a thermal party wall.

| Synthetic preset | Grid spacing | Footprint dimensions | Height range | Target clearance |
| --- | ---: | ---: | ---: | ---: |
| `rural` | 64 m | 10–18 m | 3–9 m | 20 m |
| `urban_lowrise_dense` | 32 m | 20–26 m | 6–15 m | 10 m |
| `urban_highrise_dense` | 32 m | 20–26 m | 24–60 m | 10 m |

The default radius remains 100 m pending multi-radius convergence validation; it is
the maximum minimum distance between target and neighbour footprints, not a centroid
distance. Seed is zero and the generated-building cap is 128. The versioned generator
uses signed grid coordinates and near-to-far acceptance: increasing radius preserves
every existing nearby building and identifier. The two urban presets have identical
horizontal geometry for the same seed/settings. Synthetic context avoids courtyard
voids; explicit context is preserved. Limits raise rather than silently truncate.

Context extrusions include walls, roofs and bottom caps. Read-only closure, outward
orientation and manifold checks qualify opaque static shells for global mirror
suppression. Any standalone façade shade keeps automatic mirroring enabled. Proven
invisible faces may be omitted from simulation; the full physical context remains
available to the viewer. The proof checks every receiver vertex against the outward
face plane and is conservative for every ray direction, including low solar angles.

Physical geometry uses exterior footprint dimensions and interior partition centerlines.
Generators own winding and convex horizontal decomposition. Shared coordinates are
interned on the existing 1e-8 m source-plane grid once; scene rotation preserves those
identities. Serializers only rotate vertex sequences cyclically. Validation never repairs
geometry. Roof heat-transfer surfaces cover the zone-contact area; façade overhangs
are separate shading geometry.

The minimum generated face edge is 0.010001 m. Short chamfered-shade probes against
the pinned EnergyPlus 24.2 binary confirmed vertex dropping below 0.01 m; the
application adds a 1 µm margin. Degenerate and redundant collinear face vertices
are rejected. This tolerance is independent of source-coordinate quantization.

| Custom neighbour | Rural |
| --- | --- |
| ![One supplied 18 m neighbour beside the 9 m target.](figures/viewer-custom.png) | ![Eight rural neighbours between 3 and 9 m high.](figures/viewer-rural.png) |
| Explicit footprint and 18 m height | Seed 0: 8 neighbours, 3–9 m |

| Urban low-rise dense | Urban high-rise dense |
| --- | --- |
| ![Twenty-five low-rise urban neighbours surrounding the target.](figures/viewer-urban_lowrise_dense.png) | ![The same twenty-five footprints extruded to high-rise heights, all with complete roof caps.](figures/viewer-urban_highrise_dense.png) |
| Seed 0: 25 neighbours, 6–15 m | Same footprints; heights 24–60 m |

*Screenshots from the current context example, with a 30 × 20 m target and three 3 m storeys. Each view fits its own scene, so image scale varies. The urban presets share footprints, ordering and orientation. Context roof caps remain at their actual elevations, including when target cutaway is enabled.*

These presets are controlled geometric scenarios. They do not change weather, wind exposure or EnergyPlus terrain settings. `DistrictPlan` uses actual neighbour roof maxima for conservative flat extrusions and discloses that approximation.

## What changed the results in the comparison cases?

The following plots summarize 27 accepted annual EnergyPlus cases across Gothenburg–Landvetter, Malmö–Sturup and Kiruna. These are controlled sensitivity examples, not evidence of accuracy for an individual building or a national stock. They use demonstration constructions, 30% scaled WWR, compact flat roofs, 21°C heating and 26°C cooling setpoints. The [retained plot data](figures/geometry-sensitivity-data.json) records the exact run IDs, source revision and weather identifiers.

![Changes in annual heating, cooling, transmitted solar and hourly heating and cooling peaks for three synthetic context choices in three climates.](figures/context-sensitivity.svg)

*Relative to the same rectangle with no neighbours, high-rise context increased annual heating by 7.6–13.2% and reduced transmitted solar by 28.8–34.2%. Cooling fell by 70.3–85.0% in Gothenburg and Malmö–Sturup; the Kiruna rectangle had zero baseline cooling. Context therefore mattered for solar access and cooling as well as heating in these cases.*

![Differences between perimeter/core and per-storey zoning for rectangle, courtyard and unequal-wing cases in three climates.](figures/zoning-sensitivity.svg)

*Across nine matched zoning comparisons, annual heating changed by less than 0.1%; hourly heating peaks changed by less than 0.07 kW. Cooling differences are plotted in kWh to keep near-zero Kiruna baselines interpretable. Peaks are hourly averages, not subhourly design loads. These results support per-storey zoning as an economical baseline for these cases; they do not establish that finer zoning is unnecessary for other envelopes, schedules or local comfort questions.*

Roof shape, recess depth, repeated windows and balcony detail were not varied in this 27-case comparison. The geometry illustrations above describe their implementation; they do not assign an energy benefit to each feature. Compare those features with matched physical inputs before choosing their level of detail for a workflow.

### Opaque context emission and terrain datum

Compilation preserves the complete measured neighbour shells for inspection and
mirror proofs. For static opaque, nonreflecting context, only faces at or above
the lowest outdoor solar receiver need be emitted: a sun-up ray from any receiver
cannot intersect geometry below that plane. The compiler clips such faces, retains
all original vertices above the plane, and records clipping and omissions under
`context.emission`. Exact opposing coincident faces at touching opaque prisms are
internal interfaces; duplicate aliases retain one face. Genuine outdoor receivers
below grade are preserved and are not silently moved to grade.

The 16-vertex engine workspace hint lies inside a ground footprint. For a basement
with all outdoor receivers above grade it is placed at grade, below the receivers,
instead of on the negative basement floor. This changes neither the physical
basement nor its ground heat transfer. EnergyPlus 24.2
[CalcSurfaceCentroid](https://github.com/NREL/EnergyPlus/blob/v24.2.0/src/EnergyPlus/SurfaceGeometry.cc)
warns about negative shading centroids; the strict warning policy remains intact.
See also the [shading Engineering Reference](https://bigladdersoftware.com/epx/docs/24-2/engineering-reference/shading-module.html).

### Exact context cap coalescing and convex attic walls

The 5 October 2026 national 200-building rerun exposed 13 geometry/shadow
rejections after roof preparation and weather recovery had allowed more buildings
to reach EnergyPlus. Twelve of these buildings had previously failed preparation;
one already had a small-context-face rejection. These are separate from the earlier
zero-clearance roof, below-datum shading and coincident-context repairs. Those
repairs were present in the frozen rerun; they did not guarantee that every
subsequently generated face would satisfy every engine diagnostic.

Ten cases contained small triangles on neighbouring **roof or bottom caps**, not
thermal envelope surfaces. Constrained Delaunay triangulation can create a small
ear from three almost-collinear outline vertices despite acceptable edge lengths.
EnergyPlus 24.2 `GetSurfaceData` warns for areas from 1e-6 up to, but excluding,
0.001 m². Removing such patches would change solar access and is not a general
repair. Core instead coalesces adjacent horizontal patches when their **exact
union** is convex, has at most four vertices, and passes surface validation. The
full shared-edge index bounds candidate searches; deterministic passes terminate
because each successful merge removes one patch. Coalescing also reduces ordinary
cap fragmentation without modifying the shadow-clipping method or workspace limit.

The merge retains boundary coordinates and winding and cannot fill courtyard
holes. It also checks the engine's 1e-6-radian turning-angle threshold, preventing
new quads that EnergyPlus would repair by dropping a nearly collinear vertex.
Coverage, non-overlap and area conservation are checked to the same relative
1e-9 area tolerance as horizontal decomposition. Both the top and bottom use the
same decomposition. The viewer directly fan-triangulates convex faces from the original world
vertices, preserving exact shared coordinates. This avoids projection round-trip
perturbations that caused a false courtyard-cap coverage gap in preview checks;
polygons with openings still use constrained triangulation. Complete context shells still undergo closure and mirror
eligibility checks before visibility pruning and solar-receiver clipping.
`context.cap_tessellation` records the method `exact_convex_cap_coalescing_v1`,
original/resolved patch counts, count reductions, remaining patches below 0.001 m²,
and symmetric-difference area for each neighbour footprint. The patch counts refer
to one complete cap before visibility and emission clipping.

The enclosure case was `main_attic_2` of anonymised building
`a5318d1c-ca1f-460b-98f7-9dcafe654629`. A gable ridge crossed one facade about
33 mm from its endpoint, producing two wall segments and a floor-edge T junction.
Core's precise edge noding verified the complete shell, but EnergyPlus's enclosure
test uses 1 cm point/line tolerances when inserting missing collinear points and
reported the short edge of `MAIN_ATTIC_WALL_37` as unmatched. This is a compatibility
issue in tessellation, separate from the earlier zero-clearance roof-facet defect.

For a facade with exactly one interior roof node, Core now emits the complete
wall as one convex triangle, quad or pentagon when it passes the surface and
engine-turn checks. This removes the artificial floor-edge split while preserving
ridge nodes, footprint, thermal surface area, volume, facade identity and
construction. Concave, redundant or otherwise unqualified profiles retain segment
emission. Directed-edge closure and volume checks remain mandatory for every zone;
no enclosure warning is waived.

Pinned source reference: EnergyPlus 24.2
[SurfaceGeometry.cc](https://github.com/NREL/EnergyPlus/blob/v24.2.0/src/EnergyPlus/SurfaceGeometry.cc),
functions `GetSurfaceData`, `CheckConvexity`, `isEnclosedVolume`, and
`isPointOnLineBetweenPoints`.

Fresh annual Core runner checks of all 13 retained cases recovered **six**:
five small-context-face cases and the attic enclosure case. All six passed engine
diagnostics and full output validation; annual space-heating demand changed by
at most **0.000136%** against the retained outputs. The remaining **five** small-face
cases and **two** shadow-overlap-capacity cases still reject. Some residual small
features cannot be merged without changing the measured boundary or introducing
engine-collinear vertices. They need a separately assessed preparation or
retessellation change. The overlap cases still exceed the one-million-figure
workspace after cap coalescing; increasing capacity, removing neighbours or
changing the shading method is not qualified by this repair.

Small-area warnings now classify as `invalid_geometry`, producing
`GEOMETRY_INVARIANT_FAILURE` rather than a generic warning-policy rejection.
The strict acceptance rules for remaining geometry and shadow warnings are retained.
Existing frozen study receipts and metrics are unchanged. A new campaign is required
to apply these source changes. Local replay scripts, original-case comparisons,
engine artifacts and `fixed-v3-results.json` are retained in the workflow repository
under `output/national-mf-se02-random-baseline-2026-10-05-v2-roof-weather/geometry-review`.


### Closure at the engine tolerance

Core's exact directed-edge check proves every zone closed, but EnergyPlus decides
closure with looser rules. In `isEnclosedVolume` two points are the same vertex when
**each** coordinate differs by less than 1 cm, so an edge up to about 14 mm long in plan
collapses to a point even though it passes the 1 cm Euclidean edge-length check. The
faces around it then share edges three or four times and EnergyPlus reports
`CalculateZoneVolume: N zones are not fully enclosed`, often followed by
`Entered Zone Volumes differ from calculated zone volume`.

The compiler therefore replays the pinned 24.2 test on the emitted model
(`surface_checks.validate_engine_enclosure`): unique vertices at the per-axis 1 cm
tolerance, edge counts, insertion of collinear points within 1 cm, and the engine's
rule of reporting only edges that stay open after insertion. A zone that fails raises
`GEOMETRY_INVARIANT_FAILURE` before simulation, naming the zone, the surface, the edge
end points and how many faces use it. Context shading shells are not thermal zones, so
the replay is not applied to them. The validation report records
`engine_enclosure.method = "energyplus-24.2-isEnclosedVolume-replay-1"`.

The anonymised case `tests/core/fixtures/failures/open-zone.json.gz` (#93) has a
12.8 mm footprint edge whose plan offsets are 9.9 mm and 8.1 mm. EnergyPlus merges its
end points and reported two open zones; the replay reports the same two zones. Core
does not move the footprint to repair this. A footprint-preparation change that
removes such edges would need its own assessment against party-wall contacts.

### Bounded preparation of small context caps

The seven cases remaining after exact cap coalescing were plotted from their
actual target and neighbour footprints. Five contained centimetre-scale notches
or almost-collinear context outline points that left valid but very small
triangles. The other two exceeded the polygon shadow-overlap workspace; their
implicated facade steps survived even a 10 cm footprint simplification. These
are distinct failure mechanisms.

Context preparation reuses the existing `prepared_footprints` implementation
and `FootprintCleanupSpec` through a one-part specification adapter. This invokes
the same translation, topology-preserving simplification, zero-tolerance cleanup
and displacement/area checks used for target footprints. It does not run thermal
geometry resolution. The committed `footprint-cleanup-1` policy is explicit;
context adds the exchanged-area, perimeter, courtyard and contact safeguards
below. Successful footprints also retain the shared cleanup report in
`context.footprint_cleanup.footprints[*].shared_cleanup`.

`ContextSpec.simplify_small_caps` now defaults to `True`. Core first applies
exact cap coalescing. Only a footprint that still produces a cap below
0.001 m² is considered for topology-preserving outline simplification. It tries
5 mm, 1 cm, 2 cm, then 5 cm, retaining the smallest successful tolerance. Ordinary
context footprints and all thermal target footprints are unchanged. This is a
bounded shading approximation, not an exact geometry transformation.

Every candidate must satisfy all these checks:

- Measured boundary Hausdorff displacement is at most 5 cm.
- Symmetric-difference area is at most 0.5% of that footprint's area, accounting
  for added and removed area together. Perimeter changes by at most 1%.
- Every courtyard boundary is geometrically unchanged. Target and neighbour
  boundary contacts are unchanged, and no new plan-area overlap is introduced.
- Exact cap coalescing leaves no small patches, and all prepared cap and wall
  faces pass the existing edge, area and planarity checks.
- The complete extrusion subsequently passes the usual outward manifold,
  closure, area and volume checks. Compiler and engine result validation remain
  mandatory; no warning acceptance rule is relaxed.

If a candidate fails, Core tries the next bounded tolerance or retains the
original footprint with its ordinary strict rejection. Set
`ContextSpec(simplify_small_caps=False, buildings=...)` for exact input outlines.
Synthetic generation preserves this setting when supplied an existing context.

`context.footprint_cleanup` records the policy version, bounds, each footprint's
disposition, the successful tolerance, measured displacement/area/perimeter
changes and original/prepared rings in the translated local frame. Immutable
source inputs are retained. Context volume proof uses prepared footprint area;
`source_volume_m3` separately records the original extrusion volume. Geometry is
then rotated into the target's local frame as usual.

Fresh annual EnergyPlus 24.2 replays of the retained 13 geometry rejection cases
recovered all **five** remaining small-face scenes. With the previous cap and
attic repairs, **11 of 13** now pass engine diagnostics and full annual output
validation. The maximum absolute change in annual space-heating demand across
these 11 runs is **0.000136%** relative to the retained original SQL outputs. This
is local replay evidence, not a refreshed national-cohort calibration result.

The **two shadow-overlap-capacity cases still reject**. A 1 cm context cleanup
and the ConvexWeilerAtherton clipping alternative did not resolve them. A
conservative whole-face occlusion probe could not prove any additional faces
hidden from every outdoor receiver. Raising the workspace or silently removing
these neighbours has not been qualified. Their multi-metre facade steps need a
separately validated shadow strategy rather than a larger survey-noise tolerance.

The workflow retains the original receipts, footprint overview and close-up
figures, simplification audit, fresh engine artifacts and `fixed-v5-results.json`
under the existing campaign's `geometry-review` directory. The existing campaign
metrics remain frozen; a new campaign is required to apply this Core change.


### Optional recovery for dense context shadows

The shadow-capacity cases above can be retried through an explicitly opted-in
1 m then 2 m context shading approximation. This is separate from the 5 cm
small-cap cleanup and preserves all thermal target inputs. See
[context shadow recovery](shadow-recovery.md) for bounds, retained receipts,
strict warning handling and the required sensitivity review.
