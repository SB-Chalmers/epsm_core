# Unreleased (after the year-end release)

- Resolved inputs use schema `epsm.resolved_building/2`, which stores each distinct use, with its hourly schedules, once under `uses` and refers to it by a content ID. `ResolvedBuildingInput.zones` and `.operations` still give each use in place (plus `operation_id`, `use_id` and `common_use_id`), and schema 1 is still read. Snapshot IDs and spec hashes do not change; the resolved JSON is about a third of its former size. Together with the two earlier steps, `resolve_snapshot_inputs` and reading its zones and surfaces take 49 ms instead of 97 ms on a 4-storey stand-in (#207). Schedule range checks also look each schedule up once.
- A basement can stand partly above grade: `GeometrySpec.basement_wall_above_grade_m` splits each basement wall at grade into a part against the ground and a part to outdoor air (`<facade>.basement_wall_above_grade`). EnergyPlus models are raised so their ground plane is at grade. The default `0` keeps existing geometry and hashes. epsm_rc runs these buildings too, so the RC readiness exception `rc-basement-outdoor-faces` is gone (#221, epsm_rc#150).

# Unreleased

- **Changed result.** A ventilation measure keeps the building's own airflow and timetable. The catalogue's FTX and exhaust measures used to replace them with the residential minimum, 0.35 l/s per m², so a renovated school (3.0) or office (1.3) lost most of its ventilation: heating savings were too large, and fan electricity and the number of air handling units too small. Homes keep 0.35 l/s per m² and their results do not change; no building gets less. **Run renovation studies of schools, offices and other premises again if they include ventilation, `windows_ftx` or `deep`** (#248).
- Hip roofs build on real footprints whose edges are nearly parallel or nearly in line: skeleton nodes closer than the minimum edge length are joined, keeping footprint corners. They failed on 44 of the 276 real-footprint fixtures. Gable roofs no longer fail when a footprint corner lies within 1 cm of the ridge line. Roof heights are unchanged. L-, T- and U-shaped footprints still get one gable, not one per wing (#245) (#243, #244).
- Core resolves Sveby's preschool use (table 2.1): `departments`, `kitchen` and `service` rooms, 235 days in use, and ventilation 06-18. `BuildingBuilder(building_use="preschool")` selects it. Office and school results do not change (#239).
- A school or preschool profile can carry `night_setpoint_c` and `closed_setpoint_c`, lower heating setpoints at night and on closed days. RC and EnergyPlus use the same schedule (#240).
- `day_shapes` in a school profile gives people, lighting and equipment an hourly shape that keeps Sveby's yearly totals. `system_dates` in the calendar lets heating and ventilation follow other days than people, such as a weekday timer (#241).
- The design heat load of a building works with a heating-setpoint schedule for any year. It used to fail with "Schedule calendar differs from simulation year" unless the year was 2023 (#240).
- When a footprint has points nearly in line or very close together, `readiness()` says so and gives two fixes that work, instead of asking for "reviewed footprint cleanup" (#237).
- A basement can stand partly above grade: `GeometrySpec.basement_wall_above_grade_m` splits each basement wall at grade into a part against the ground and a part to outdoor air (`<facade>.basement_wall_above_grade`). EnergyPlus models are raised so their ground plane is at grade. The default `0` keeps existing geometry and hashes. epsm_rc runs these buildings too, so the RC readiness exception `rc-basement-outdoor-faces` is gone (#221, epsm_rc#150).
- When EnergyPlus is not found, the error says where to download version 24.2, the three ways to point at it (`ENERGYPLUS_EXE`, `PATH` or `energyplus=`) and that the `epsm_rc` engine needs none. `Weather` prints one short line that ends with a next step (#217).
- Restoring a snapshot skips work on inputs that are already validated: equal element constructions are decoded once, the freshly decoded construction set and HVAC system are not copied again, the restored state is serialised only when `snapshot()` needs it, and unchanged use schedules are range-checked once per content. With the earlier 20 % speed-up, `resolve_snapshot_inputs` is about 1.6 times as fast as before either change, with byte-identical resolved inputs (#207).
- With heating delivery, `apply_delivery` now also reports `dhw_carrier_input_kwh`: the energy the heating system buys to heat domestic hot water (demand divided by efficiency and any heat-pump COP, with no distribution loss). EnergyPlus and RC runs both report it. Buildings with an exhaust-air heat pump are unchanged, because it already covers hot water. Existing outputs do not change (#214).
- `resolve_snapshot_inputs` is about 20 % faster: each hourly use schedule is encoded once instead of once per zone, and `BuildingSnapshot.to_building()` no longer re-encodes the snapshot it came from. The resolved inputs are byte-identical (#207).
- `Weather.validate` and `validate_epw_calendar` parse a weather file once per content and year instead of on every call, so a study whose cases share one EPW validates it once: 200 checks of one file take 0.6 s instead of about 34 s (#206).

- `BuildingSnapshot.quantities()` is computed once per snapshot content and shared, instead of rebuilding the Building on every call. On a six-building `Portfolio.evaluate` run with RC this saves about 12 %; results are unchanged (#204).

## Renamed or removed

`Building.run()` now uses the RC engine when no engine is named: `engine="rc"`
replaces `engine="energyplus"` as the default, the same default as epsm's
`Building.simulate()` and `evaluate()`. Pass `engine="energyplus"` to keep EnergyPlus.
Without epsm_rc installed, the error says to install it or to pass
`engine="energyplus"` (#233).

One name per engine: write `"rc"` or `"energyplus"`. `Building.readiness(engine="rc")` is
accepted as `engine("rc")` already was, and `"epsm_rc"`, the name results store, still works.
The undocumented short form `engine("eplus")` is removed with no alias; use
`engine("energyplus")`. An unknown engine names the valid choices (#220).

`Building.readiness(weather=...)` is removed with no alias: the argument was accepted
and never used. Call `Building.readiness(engine=...)`; `Building.check(weather=...)` and
`Engine.check(building, weather=...)` keep their `weather` argument (#229).

The top level of `epsm_core` is now a short list: `Building`, `BuildingSnapshot`,
`Weather`, `Footprint`, `Readiness`, `SimulationResult`, `engine`, `Engine`,
`available_engines` and `apply_delivery`. The other 106 names are imported from their
modules. The objects are the same; only the import line changes, and there are no
deprecated aliases ([#177](https://github.com/SB-Chalmers/epsm_core/issues/177), option A
of [#170](https://github.com/SB-Chalmers/epsm_core/issues/170)).

| Old name, as `epsm_core.<name>` | Use instead |
| --- | --- |
| `BuildingBuilder` | `epsm_core.builder.<name>` |
| `AuthoringLink`, `BuildingElement`, `Equipment`, `HVACSystem`, `HVACTemplateResolution`, `InputAssignmentReport`, `OperationProfile`, `RenovationStage` | `epsm_core.building.<name>` |
| `run_building`, `thermal_construction` | `epsm_core.building_adapter.<name>` |
| `CompilationReport`, `EnergyPlusCompiler` | `epsm_core.compiler.<name>` |
| `solve_element_insulation` | `epsm_core.constructions.<name>` |
| `synthetic_context` | `epsm_core.context.<name>` |
| `DHWProfileSpec` | `epsm_core.dhw.<name>` |
| `DistrictPlan` | `epsm_core.district.<name>` |
| `EnergyPlusEngine` | `epsm_core.engines.<name>` |
| `InternalGainSeries`, `resolve_internal_gains` | `epsm_core.gains.<name>` |
| `GenericOtherProgramme` | `epsm_core.generic_programme.<name>` |
| `geometry_scene_data` | `epsm_core.inspection.<name>` |
| `EndOfLifeInventory`, `InPlaceQuantity`, `MaterialFlows`, `MaterialInventory`, `MaterialQuantity` | `epsm_core.inventory.<name>` |
| `SvebyNonResidentialSpec` | `epsm_core.nonresidential.<name>` |
| `delivery_output_capabilities`, `output_capabilities`, `output_label`, `release_output_capabilities` | `epsm_core.outputs.<name>` |
| `preflight_energyplus` | `epsm_core.preflight.<name>` |
| `GeometryPolicy`, `GeometryPreparationResult`, `prepare_geometry` | `epsm_core.preparation.<name>` |
| `resolve_operating_profile`, `ResolvedOperatingProfile` | `epsm_core.profile_resolution.<name>` |
| `ProgramBlend`, `ProgramComponent` | `epsm_core.programs.<name>` |
| `run_pvwatts` | `epsm_core.pv.<name>` |
| `quantity_takeoff` | `epsm_core.quantities.<name>` |
| `AddInsulation`, `apply_renovation`, `ChangeAirflow`, `InstallFVP`, `InstallPV`, `ReplaceGlazing` | `epsm_core.renovation.<name>` |
| `resolve_building`, `ResolvedBuildingInput` | `epsm_core.resolved.<name>` |
| `EnergyPlusRunner`, `SimulationError` | `epsm_core.runner.<name>` |
| `scene_data`, `scene_schema` | `epsm_core.scene.<name>` |
| `natural_exchange_for_total`, `with_self_draught_total` | `epsm_core.self_draught.<name>` |
| `CompilerSettings`, `HourlyOutputRequest` | `epsm_core.settings.<name>` |
| `AirflowSpec`, `ApartmentLayoutSpec`, `ApartmentType`, `AssessmentReference`, `BalconySpec`, `BuildingPart`, `BuildingSpec`, `ClimateSpec`, `ConstructionSpec`, `ContextBuilding`, `ContextSpec`, `DatasetReference`, `DeliverySpec`, `EnvelopeSpec`, `FacadeOverride`, `FacadeSpec`, `FootprintCleanupSpec`, `FoundationSpec`, `FVPSpec`, `GainPartitionSpec`, `GeometrySpec`, `GlazingSpec`, `GroundTemperatureSpec`, `HeatingDeliverySpec`, `LayerSpec`, `MaterialSpec`, `MeasuredWindow`, `OverhangSpec`, `PartyWall`, `PartyWallNeighbor`, `PhysicalQuantity`, `ProvenanceSpec`, `PVSpec`, `QuantityChange`, `RenewablesSpec`, `RenovationRecord`, `RoofSpec`, `SchedulePeriod`, `ScheduleSpec`, `SourceRecord`, `UnconditionedExchangeSpec`, `UseSpec`, `WindowLayoutSpec`, `WindowPattern`, `ZoneUseSpec`, `ZoningSpec` | `epsm_core.specs.<name>` |
| `SvebyResidentialSpec` | `epsm_core.standards.<name>` |
| `climate_from_epw` | `epsm_core.weather.<name>` |

## New

- **Short printouts.** Printing a `Footprint` gives one line with its vertex count, holes
  and area instead of every coordinate, and printing an EnergyPlus engine ends with the
  next step (#203).
- **Staged renovation walkthrough.** [A staged renovation of one house](docs/staged-renovation.md)
  takes one house from a roof-edge outline to a two-step plan: facade and wall offsets, a
  heated basement, existing equipment, roof boards in 2027 and a heat pump in 2032. Its
  code runs in the test suite. (#188)
- **Existing heat generators and ventilation units.** `measures.with_existing_equipment(
  building, renovations, design_outdoor_temperature_c=)` installs the equipment a building
  already has: its heat generator (district-heating substation or boiler, from the heating
  carrier) in kW sized from the design heat load, and its exhaust fan or air handling unit
  per item. Products and their factor references come from Data. Without a design
  temperature the generator is left out and the reason is logged. A heat-pump measure now
  removes the existing generator, and a ventilation measure the existing fan or unit, so a
  stage's `material_flows.removed` and `end_of_life_quantities()` include them. Installation
  rows in the material inventory now carry their product family as `role` (such as
  `heat_pump` or `heat_generator`) in place of `installation`. (#182)
- **Fan power from ventilation measures.** A ventilation measure whose template carries
  `delivery.heating.specific_fan_power_w_per_l_s` now sets it on the building's heating
  delivery, so delivered energy after an upgrade includes the new fans. A building
  without a heating delivery keeps reporting ideal loads and the value is left out. (#174)
- **API reference.** A Sphinx reference in `docs/reference` builds from the docstrings
  with `-W` and runs their examples as doctests (`pip install "epsm_core[docs]"`). It
  is rebuilt after merges into `dev`. (#137)
- **Researcher verbs and the shared results shape.** `building.check(engine)` and
  `building.run(weather=..., engine=...)` use the handbook's verbs on the building
  itself. `SimulationResult` gains `table()`, `to_dataframe()`, `plot(kind)` and
  `export(path)` (install the new `results` extra for pandas and Matplotlib).
  `Building`, `Readiness` and `SimulationResult` printouts now end with the next step,
  and a result no longer prints its hourly arrays. `readiness()` stays as the detailed
  check. (#136)
- **Published JSON Schemas.** Each release attaches `building.schema.json`,
  `simulation-result.schema.json`, `scene.schema.json` and `building-spec.schema.json`
  (`epsm-core schemas <directory>` writes them). `SimulationResult.to_dict()` and
  `from_dict()` give results one JSON format, `epsm.simulation_result/1`, for every
  engine. Tests validate saved buildings and EnergyPlus and RC results against the
  schemas. See [data formats](docs/schemas.md). (#134)
- **Construction year.** `Building(construction_year=1965)` records the year the
  building was built, for the age of existing components in LCA. Snapshots that
  carry it use `epsm.building/10`; all other snapshots are unchanged. (#161)
- **Readiness parity between engines.** `epsm_core.parity.readiness_gaps(reference,
  other)` lists what an engine refuses among buildings EnergyPlus accepts, over a set
  of buildings that each add one feature (`parity_buildings()`). Each gap names the
  documented exception that explains it (`READINESS_EXCEPTIONS`). The check runs in
  Core CI against Core's record of RC's limits, and fails on any undocumented gap. It
  found one new case, cold attics without a declared outdoor exchange, which RC now
  runs. See
  [readiness parity](docs/engines.md#readiness-parity). (#127)
- **One engine interface.** `epsm_core.engine("energyplus" | "rc", **options)` returns
  an engine with `name`, `assumptions`, `check(building, weather=None)` and
  `run(building, weather=, directory=None)`. EnergyPlus implements it as
  `EnergyPlusEngine`; other engines register under the `epsm_core.engines` entry-point
  group, so Core does not import them. `available_engines()` lists what is installed.
  `apply_candidates(..., year=)` applies catalogue candidates as a dated stage. See
  [simulation engines](docs/engines.md). (#126)
- **Dated renovation steps.** `building.renovate(*measures, year=2027)` gives a step a
  calendar year, so a staged package is a sequence of dated building states. The year
  is on `RenovationStage.year` and `MaterialFlows.year`, and `lineage_to_dict()` /
  `restore_lineage()` keep it. Steps are either all dated or all undated, and years
  never decrease. Undated steps and older saved lineage work as before. See
  [dated renovation steps](docs/physical-building.md#dated-renovation-steps). (#124)
- **Conditioned attics.** `RoofSpec(topology="conditioned_attic")` on a pitched roof makes
  the attic a heated room: its roof shell is the insulated `top` envelope, gable walls are
  exterior walls, and the floor below it is an intermediate floor (also in the physical
  inventory). Per-storey zoning gives it its own zone; whole-building zoning merges it
  with the storeys below using the actual shell volume. Conditioned floor area and volume
  include it. Cold attics give the same epJSON as before. epsm_rc does not model it yet.
  See [conditioned attics](docs/roofs-and-basements.md#conditioned-attics). (#130)
- **Quantities still in place.** `Building.end_of_life_quantities()` lists every
  occurrence still installed, with the stage and measure that installed it, for
  end-of-life accounting (`after_stage=` for an earlier state). Removed material stays
  in each stage's `material_flows.removed` (#132).
- **Facade and wall offsets.** `GeometrySpec.facade_offset_m` (outer face of the facade
  inside the supplied outline, for roof-edge outlines) and `wall_offset_m` (thermal plane
  further inside, such as half the wall thickness) inset every exposed edge while keeping
  facade IDs. Shared part contacts and party walls stay in place. Footprints, facades,
  areas, the thermal model and the physical inventory use the inset; zero offsets are
  not serialised, so existing geometry keeps its JSON and hashes. See
  [facade and wall offsets](docs/geometry.md#facade-and-wall-offsets). (#129)
- **Measured windows.** `FacadeSpec.measured_windows` takes `MeasuredWindow` polygons in
  facade coordinates (distance along the facade, height above the storey floor) and uses
  them instead of the generated layout on their facade storey. Non-rectangular windows
  are split into three- and four-vertex EnergyPlus panes with the same total area;
  reveals and overhangs follow the polygon. `FenestrationSurface:Detailed` now writes the
  pane's actual vertex count. Buildings without measured windows give the same epJSON.
  epsm_rc does not read them yet and readiness says so. See
  [measured windows](docs/geometry.md#measured-windows). (#128)
- **One delivery and PV step for every engine.** `epsm_core.apply_delivery(spec,
  space_heating_kwh=..., dhw_kwh=..., exhaust_temperature_c=..., reference_area_m2=...,
  airflows=...)` returns the FVP, space-heat delivery and PVWatts hourly arrays in kWh.
  The EnergyPlus runner now calls it, and EnergyPlus results are unchanged (checked hour
  by hour against the previous runner). Reduced engines such as epsm_rc call the same
  function, so PV stays a single SAM PVWatts implementation. (#125)
- **Heat-pump renovation.** `apply_candidates(building, heat_pump,
  design_outdoor_temperature_c=...)` applies epsm_data's `install_heat_pump` candidates.
  The measure replaces only the heating delivery (carrier and seasonal COP), so airflow
  and PV stay as they are, and both engines pick up the new generator through
  `apply_delivery`. The unit is sized from the steady design heat load, following the
  structure of EN 12831-1: U times area over the envelope (ground elements at half the
  temperature difference, plus the declared thermal-bridge allowance), ventilation after
  heat recovery, infiltration and natural exchange, multiplied by the gap between the
  highest heating setpoint and the design outdoor temperature (the site's DVUT). The
  stage reports `heating_capacity_kw` and the conductances behind it, and the heat pump
  is installed as a product per kW. Buildings without heating delivery, with an
  exhaust-air heat pump, or with a carrier the measure does not replace get a clear
  error, as does a missing design temperature. Installations now accept the unit `kW`.
  Needs the epsm_data release with the heat-pump measure. (#146)
- **Rated capacity in the material inventory.** Inventory rows gain `capacity_kw`, set
  for installations counted per kW such as heat pumps, so LCA can apply a per-kW
  factor. (#153)
- **Footprints from GIS files and OpenStreetMap.** `epsm_core.gis` reads GeoJSON,
  shapefiles, GeoPackages and other GDAL vector files, OpenStreetMap ways and
  multipolygon relations (through Overpass) and saved Overpass responses. Each
  footprint is projected into a metric CRS (UTM by default, or `target_crs`), keeps
  holes, parts and source properties, and `GisFootprint.geometry()` extrudes it with
  storey count and height taken from the caller or from source tags, never filled in.
  New optional extra `gis` (`pyproj`, `pyogrio`). The code comes from
  `epsm_rc.gis_footprint`, which can now deprecate its copy; unlike that copy it keeps
  real projected coordinates, and assembles relations with courtyards and split outer
  rings. See [geometry](docs/geometry.md#footprints-from-gis-files-and-openstreetmap). (#133)

## EnergyPlus build

Core is now tested with the official re-release of EnergyPlus 24.2.0 (tag v24.2.0a, build
94a887817b), which fixes two bugs in the original 24.2.0 and is the build every EPSM package
uses. Results on the sample buildings are the same on both builds (#225).

## Fixed

- **Roof boards insulate compact roofs.** A layer addition authored for the `ROOF` of
  compact roofs, such as the catalogue's stone-wool roof boards, now renovates the top
  boundary of each compact part, where before it applied to no building. Layer additions
  limited to a roof topology now check the building's own roofs when no `roof_topology`
  is passed, so attic loose fill no longer applies to a compact roof. A test checks that
  every standalone catalogue candidate changes at least one reference building. (#176)
- **Tiny window panes.** A window piece whose edges pass the 0.01001 m limit can still be
  smaller than 0.001 m², where EnergyPlus 24.2 warns "Very small surface area" and Core
  rejects the run as invalid geometry. Window placement now omits panes below 0.0011 m²
  and reports why in the facade's `opening_suppression_reason`, so one sliver no longer
  rejects the whole building. Larger windows are unchanged. (#147, epsm#63)
- **Measured windows in the physical inventory.** `Building.elements` and `quantities()`
  now use the measured window area on facade storeys that have measured windows, instead
  of the generated WWR layout, so wall and glazing quantities match the thermal model.
  (#152)

## Changed

- **The floor over a heated basement is an intermediate floor (results change).** A
  building with a conditioned basement used to give its ground-level floor the
  `GROUND_FLOOR` role and construction, often an insulated slab, so EnergyPlus saw a
  second slab between two heated storeys and the material inventory counted it. That
  floor now takes the `INTERMEDIATE_FLOOR` role and construction, as the record route
  already did. Energy results and material inventories change for every building with a
  heated basement; rerun catalogue cohorts that include them. Unheated basements keep the
  `GROUND_FLOOR` cellar ceiling, and a `GROUND_FLOOR` replacement or basement-insulation
  measure no longer touches the floor over a heated basement. Changing
  `basement_conditioned` on a building that already has constructions gives that floor
  the construction of its new role; an element keeps its own construction only while
  its role stays the same. (#158)
- **Publishing to PyPI.** Publishing to PyPI: tagging `v<version>` now runs
  `.github/workflows/release.yml`, which builds the sdist and wheel, checks them with
  twine and that the tag names the package version, and publishes them to PyPI by trusted
  publishing (GitHub environment `pypi`, no stored token). (#140)
- **Static package version.** The version is written in `pyproject.toml`, so tools can
  read it without building, and a test keeps it equal to `epsm_core.__version__`. The
  package metadata now carries the README, project links and classifiers, and CI installs
  the built wheel in a fresh environment before a merge. (#140)
- **EPW files are read by smhi2epw.** `Weather.from_epw`, `climate_from_epw` and
  `validate_epw_calendar` now use the shared EPSM reader, `smhi2epw.read_epw` and
  `read_epw_header`, instead of Core's own parser. smhi2epw becomes a dependency (it brings pandas, pvlib and
  requests). Location, declared year, calendar checks and returned values are unchanged on
  the 22 EnergyPlus, RC and smhi2epw weather files we compared. Two things differ: error
  messages now use smhi2epw's wording (for example `EPW column 'dry_bulb' is missing`),
  and malformed header lines, inconsistent minutes or a dew point above the dry-bulb
  temperature are now rejected. Needs the smhi2epw release with stream reading
  (SB-Chalmers/smhi2epw#34); the dependency floor is raised at the release. (#135)

# Core 0.11.0 — fewer rejected runs, new footprints and a release capabilities file (1 December 2026)

0.10.3 was prepared but never released; its changes ship here. Most runs that Core
accepted before give the same results. The exceptions, each described below:
`l_shape` and `u_shape` inputs with a section under 1 m now raise, pitched roofs
with an attic wall between 0.001 and 0.002 m² move slightly, and run identities change
because the warm-up settings and Core's source hash are part of them.

## New

- **T, H and courtyard footprints.** `Footprint.t_shape`, `Footprint.h_shape` and
  `Footprint.courtyard` join `l_shape` and `u_shape`: axis-aligned, anchored at (0, 0),
  and each rejects non-numeric, nonfinite, nonpositive or non-fitting dimensions with a
  `ValueError` naming the parameter. See [geometry](docs/geometry.md). (#99)
- **Courtyards and multi-part zone floors under Kiva.** A zone ground floor with a hole
  or several parts is split into hole-free pieces, each on its own `Foundation:Kiva`
  with a share of the exposed perimeter that keeps the zone's `A / P_exp`; basement
  pieces follow their own ground walls. `report.data["foundation"]["split_floors"]` lists
  the pieces and is `[]` when nothing was split. Before, such floors were rejected and only
  prescribed ground temperatures worked. Hole-free floors give the same epJSON. See
  [foundations](docs/foundations.md). (#101)
- **RC reveals and balconies.** `Building.readiness(engine="epsm_rc")` no longer lists
  reveals and balconies as unsupported when a stable epsm_rc 0.13.0 or later is
  installed. A new keyword `rc_facade_detail_shading` (None detects the installed RC)
  sits next to `rc_overhang_shading`, and the two are checked independently.
- **Plain labels.** Every row of `output_capabilities()` has a short `label` and a
  one-sentence `description` (e.g. "Space heating demand"), also available from
  `output_label(name)`. Names, units and availability are unchanged; the format stays
  `epsm-output-capabilities/1` because the fields are additive. (#98)
- **Release file.** Each published release attaches
  `output-capabilities-energyplus.json`: `release_output_capabilities()`, the
  catalogue without a building plus `core_version`. `epsm-core output-capabilities
  DIR` writes it locally. EPSM Studio reads it instead of keeping its own list. (#98)
- **Derived outputs.** `derived_outputs` names products computed after a run.
  `delivered_energy` comes from `epsm_core.delivered_energy` and needs explicit
  heating or FVP delivery; it is not an engine result field. (#98)
- **Sliver attic walls.** A pitched roof no longer closes its attic with a wall smaller
  than EnergyPlus accepts. Every generated attic wall is now at least 0.002 m²
  (EnergyPlus 24.2 warns below 0.001 m² and acceptance rejected the run as
  `GEOMETRY_INVARIANT_FAILURE`). Core lifts the roof nodes of a smaller wall by at most
  0.1 m, records `sliver_attic_wall_removal` in the graph approximations, and leaves
  plan coordinates and roof coverage unchanged. Buildings whose attic walls are all at
  least 0.002 m² give the same results. A wall between 0.001 and 0.002 m², which
  EnergyPlus accepted, is now lifted too, so those buildings move slightly. The
  anonymised case `sliver-attic-wall` now passes EnergyPlus 24.2; its attic volume grew
  by 0.23 % and its roof area changed by −0.01 %. See
  [sliver attic walls](docs/roofs-and-basements.md#sliver-attic-walls). (#92)
- **Warm-up limit.** `CompilerSettings` now exposes `maximum_number_of_warmup_days`
  (default 50, was fixed at 25), `minimum_number_of_warmup_days` and both convergence
  tolerances. Runs that converged within 25 days give the same results; only their run
  identity changes. A zone that still does not converge is reported as
  `WARMUP_CONVERGENCE_FAILURE` instead of `ENERGYPLUS_NUMERICAL_FAILURE`. (#90)
- **Minimum section thickness for parametric footprints.** `Footprint.l_shape`, `u_shape`,
  `t_shape`, `h_shape` and `courtyard` take a keyword `min_section_m`, default 1.0 m.
  Every wing, base, stem, crossbar, bridge, wall, cut, notch, recess and courtyard opening
  must be at least that wide, and the `ValueError` names the section, its value and the
  limit. **Behaviour change:** `l_shape` and `u_shape` inputs that leave a section under
  1 m now raise; pass `min_section_m=0` to get the previous strict-fit limits. No shipped
  test or demo uses such inputs. `l_shape` and `u_shape` now also reject non-numeric,
  nonfinite and nonpositive dimensions with a `ValueError` naming the parameter, like the
  other constructors, and their messages for a cut or notch that does not fit changed.
  Custom outlines passed to `Footprint(exterior=..., holes=...)` are not checked. (#100)

## Fewer rejected runs in dense and complex stock

Runs that are accepted today give the same results. These changes act only on runs that
Core used to reject; each one records what it did in the run's diagnostics.

- **Shadow capacity.** The opt-in context-shadow retry (`recover_context_shadows=True`)
  now keeps each simplified neighbour that preserves contact and leaves the rest exact,
  instead of skipping the whole candidate. If simplified scenes still exceed the
  PolygonClipping capacity, a last candidate drops neighbours that rise less than 5°
  above the horizon from the target (`prune_low_obstructions`). On 20 accepted
  buildings with 40–97 neighbours this changed annual heating demand by 0.00 to
  −0.09 %. (#91)
- **Closed attics with approximate view factors.** EnergyPlus's incomplete-view-factor
  warning is accepted for an unconditioned generated attic when the reciprocity
  tolerance is at most 0.02 and the row sum is within 0.5 % of ideal
  (`attic-view-factor-reciprocity-1`). Other zones, larger tolerances and open shells
  are still rejected. (#93)
- **Zones open at the engine's tolerance fail before simulation.** EnergyPlus treats
  points within 1 cm on every axis as one vertex, so a footprint edge of about 1–1.4 cm
  can open a zone that Core's exact check proves closed. The compiler now replays
  EnergyPlus 24.2's enclosure test and raises `GEOMETRY_INVARIANT_FAILURE` naming the
  zone, surface and edge, instead of a `not fully enclosed` warning after the run.
  Zones EnergyPlus sees as closed are unaffected. (#93)
- **Psychrometric review, version 2.** Up to 20 wet-bulb temperature excursions (was 5)
  and 3 near-freezing iteration-limit events (was 1) per annual run. The resultant now
  has to be a physical wet bulb for the input (at most the dry bulb, within 15 K)
  instead of within 0.5 °C of zero. Two rejected runs rerun at 12 and 20 timesteps per
  hour kept their warnings and changed annual heating by under 0.03 %. (#94)
- **Signal kills.** An EnergyPlus process stopped by a signal (for example an
  out-of-memory kill) is now an `EXTERNAL_ENVIRONMENT_FAILURE`, not a numerical
  failure. Its diagnostics name the signal (`terminating_signal`, for example
  `SIGKILL`) next to the raw return code. (#95)
- **Model size.** The compile report carries `model_size` (zones, heat transfer,
  fenestration and shading surfaces, shading vertices, and Kiva foundations and floor
  area), and signal-killed or timed-out runs copy it into their diagnostics. Batch
  runners can send the largest models to their own jobs with fewer parallel runs and a
  longer timeout. Run identities do not change. (#95)
- Anonymised failing cases and a reproduction script are in
  `tests/core/fixtures/failures/`.

# Core 0.10.2 — faster snapshots and surface checks (13 November 2026)

Results are unchanged. Capturing, resolving and checking a Building costs less:
each distinct construction is encoded once per building instead of once per
element (snapshots, resolved inputs and the `elements` setter), a snapshot is
serialised once, hourly gains are converted in one call, and the planar-polygon
checks in `surface_checks.properties` avoid NumPy's general `roll`, `cross` and
`delete` on small arrays, with window checks reusing their parent surface's
result. With RC 0.12.2, one `simulate_building` call on a five-storey building
with a neighbour and overhangs takes about 18% less CPU time; hourly results,
totals and diagnostics are byte-identical. Only content hashes of the installed
sources (and run identities that include them) change.

# Core 0.10.1 — RC overhang readiness (13 November 2026)

RC readiness accepts facade overhangs, both facade-wide and per override, when
the caller declares `rc_overhang_shading=True`, for adapters such as RC 0.12.1
that implement the ISO 13790 Annex G.5.4.3 hourly overhang method. By default,
an installed stable RC release >=0.12.1 declares that support. Missing, older or
unrecognized RC releases keep the rejection. The capability applies only to
`engine="epsm_rc"`. Reveals and balconies stay unsupported for RC, even with
overhangs present, and EnergyPlus readiness is unchanged.

# Core 0.10.0 — element U-value authoring and measured self-draught (31 October 2026)

`natural_exchange_for_total` and `with_self_draught_total` set a self-draught
building's natural exchange from a measured total air change, net of that building's
envelope infiltration and at least 0.05 ACH. Epsm_data's measured-use profile gives
such a total. Other topologies are returned unchanged.

`solve_element_insulation` derives a Data Element with an explicitly selected
component/layer solved for a Core nominal U target. The Building convenience
`assign_element_u_value` applies the operation atomically to selected physical
elements. Actual materials, fractions, installed occurrence IDs and immutable
history remain intact; physical material quantities follow the new thickness.
Targets use the role-specific films ``thermal_construction`` reports. Unsupported unequal
constituent depths, windows, invalid selections and infeasible bounds fail.
These are additive APIs; saved formats, existing solver behavior and existing
return types stay unchanged. No renovation intervention is inferred.

Tested with RC 0.12.0 (ISO 52016-1 default, named settings) without changes: Core
passes no RC settings and its RC readiness gate already matches RC 0.12, which
models cold attics and conditioned basements and still rejects unconditioned
basements. A readiness test now pins that gate.

# Core 0.9.1 — installing measure per occurrence (30 October 2026)

Each renovation stage records which measure installed each new material
occurrence (`RenovationStage.installed_by`, `installing_measure`). Lineage saves
and restores it, so LCA can replace renovation work when its service life ends.

# Core 0.9.0 — catalogue renovation and thermal-bridge surcharge (29 October 2026)

`epsm_core.measures.apply_candidates` applies epsm_data renovation candidates
through `Building.renovate`, the single renovation path. Each payload type has
one resolver; each operation type one applier (`renovation_apply.APPLIERS`).
Quantity drivers come from geometry (`takeoff.py`), installed products persist as
`Installation` records (snapshot schema 9 when present), and dependent sealing is
added after window or wall measures with a logged default reduction.
`delivered.delivered_energy` converts a simulation result into hourly purchased
and exported energy per carrier, netting PV hour by hour. Physical boundaries
select their construction by source role (compact roof, soil slab). Requires the
epsm_data renovation catalogue and `epsm_data.contract`.

`EnvelopeSpec` and `Building` carry `thermal_bridge_delta_u_w_m2k`, TABULA's absolute
thermal-bridge surcharge. `epsm_core.bridges.thermal_bridge_uplifts` turns it, or the
existing uplift fraction, into one uplift per bridged role, and the EnergyPlus compiler
applies those uplifts; a spec rejects both representations at once. RC 0.11.0 reads the
same helper. Requires Data 0.7.0.

# Core 0.8.2 — output discovery

`output_capabilities` describes exact normalized signal names, resolutions,
scopes, units and conditional delivery/PV availability without initializing an
engine. Complete public Building resolution also supplies exact zone-temperature
keys. Free-text additional EnergyPlus requests remain explicitly unverified.
Shared delivery accounting has a public descriptor handoff for reduced engines.
Existing annual EUI, peak and maximum-temperature scalars now retain unit labels;
their numerical values and existing result formats are unchanged.

# Core 0.8.1 — RC context readiness

RC readiness accepts explicit context buildings when the caller declares
`rc_context_shading=True`, for adapters such as RC 0.8.3 that implement the ISO
13790 hourly horizon method. By default, an installed stable RC release >=0.8.3
declares that support, including the umbrella EPSM preflight. Missing, older or
unrecognized RC releases retain the rejection that prevents silently ignored
neighbours. RC 0.8.3's checked
physical handoff works across both older and current Core releases. Facade
overhangs, reveals and balconies remain unsupported by that adapter. Physical
context, scene exports, EnergyPlus compilation and thermal input formats retain
their existing contracts.

# Core 0.8.0 — separate viewer ownership

- Browser rendering, JavaScript assets, local preview hosting and optional
  notebook widgets move to the independent `epsm_viewer` package. Core has no
  viewer runtime dependency.
- `Building.scene()`, `GeometrySpec.scene()` and `BuildingSpec.scene()` export
  detached `epsm.scene/1` polygons, opening rings, metric coordinate information
  and inspection metadata. Physical Building exports retain owner and snapshot
  identities. No weather, engine, server or browser is required.
- The removed `.view()`, `.widget()`, `preview_geometry`, viewer module and
  `epsm-core view` APIs have explicit replacements in the
  [viewer migration guide](docs/viewer-migration.md). Rendering triangulation and
  display lifecycle now belong to Viewer; Studio owns application adapters.
- This pre-1.0 API break changes display ownership. The scene format remains
  `epsm.scene/1`; physical inputs, numerical methods and engine output formats
  retain their existing contracts. Install the independent Viewer artifact
  explicitly when display is needed.

# Core 0.7.1 — shared snapshot preparation

- Physical snapshot resolution shares one validated conversion, geometry graph
  and physical owner mapping. The advanced `resolve_snapshot_inputs` handoff
  returns that specification, read-only resolved view and caller-owned Building.
  Existing snapshot and resolved export formats are unchanged.
- Snapshot restoration decodes each physical assignment once. The read-only
  resolved view parses its JSON once on inspection while detached exports and
  portable serialization retain their existing behavior.
- `hourly_schedule_scope()` shares immutable expansions within one preparation
  and calculation call, including nested validation and energy accounting.
  Independent calls retain no schedule cache.
- EPW calendar validation accepts an explicit captured text stream as well as a
  path. Reduced domains can pass validated airflow directly to
  `heating_delivery_for_domain`, sharing the existing energy accounting without
  constructing a compiler report or reconstructing airflow models.
- Geometry cache implementation identity is captured lazily once per process.
  Restart after editing sources; later lookups do not reread or check source
  metadata. The cache still returns detached working graphs.
- The ten-layer construction limit belongs to EnergyPlus readiness, preflight
  and compilation. RC and physical snapshot inspection accept longer explicit
  constructions. Existing numerical behavior is preserved.

See [prepared geometry and shared inputs](docs/geometry-cache.md).

# Core 0.7.0 — physical roofs and basement controls

- Cold attics retain their separate ceiling, actual sloped weather-shell area and
  gable walls. Shell and ceiling constructions remain explicit physical inputs;
  thermal faces and material quantities refer to the same installed elements.
- Conditioned basement slabs, ground walls and internal separating floors retain
  their physical boundaries and shared-wall ownership. A separating floor is not
  counted as an additional ground boundary.
- Physical Buildings retain declared `zone_uses` and `unconditioned_exchange`
  through snapshots and the EnergyPlus handoff. No attic ventilation rate or
  basement thermostat is inferred by Core.
- Snapshot format 8 stores these operations. Older formats remain readable and
  keep their identity until edited. Old incomplete attic inventories or outdated
  basement-interface metadata require explicit geometry regeneration before
  simulation; stored inventories are not silently relabelled.
- RC 0.7.0 consumes the new roof/domain inputs under its separately declared
  reduction policies. Pitched roofs on touching parts and ambiguous physical
  interfaces retain explicit support limitations. Catalogue defaults are unchanged.

See [supported geometry and migration](docs/roofs-and-basements.md) and the
[public authoring example](examples/roofs_and_basements.ipynb).

# Core 0.6.0 — shared-wall boundaries

- Confirmed geometric contact is an explicit adiabatic modelling assumption,
  independent of the neighbour's heating evidence. Partial horizontal and
  vertical contacts preserve the exposed wall remainder.
- Physical windows and thermal windows use the same outdoor exposure. Physical
  opaque contact area remains installed, including material mass and capacity.
- Flat compact attached conditioned parts retain shared walls once, with internal
  thermal mass and no outdoor conduction or gains on that area.
- `PartyWallNeighbor` and `GeometrySpec.with_party_wall_contacts` detect opposing
  collinear wall edges from supplied metric footprints and heights. Exact contact
  is the default; up to 0.1 m tolerance is an explicit sensitivity assumption.
- Physical snapshot format 7 records each element's boundary. Formats 1–6 remain
  readable without rewriting unchanged snapshots. RC needs 0.6.0 or later to
  consume the boundary-aware physical inventory. Catalogue defaults are unchanged.

See [scope and migration](docs/party-walls.md). Package release checks and tested
revisions are recorded with the coordinated release.

# Release 0.5.0 — 18 October 2026

Physical conversion resolves geometry once and reuses it for surface and internal
mass assignments. Advanced conversion, inspection and compiler calls accept an
explicit bounded `GeometryCache`; every consumer receives detached working
geometry and current material/operation assignments. Cached lookup fingerprints
installed sources and invalidates geometry, window-placement and shading edits.

The numerical and physical input contracts are unchanged. Data 0.6.0 remains the
minimum dependency. See [prepared geometry](docs/geometry-cache.md) for cache
ownership, source-file access, clearing and examples. Core 0.5.0 is the supported
Core version for RC 0.5.0's optional preparation reuse.

# Release 0.4.0 — 15 October 2026

Core consumes shared Data archetypes and operating definitions and assigns validated inputs atomically to physical Buildings. Replace/fill modes retain geometry, material quantities, provenance and renovation lineage; rejected assignments leave the Building unchanged.

This minor release removes migrated redundant profile selectors. Use Data definitions and Core's documented physical converters and calendar builders; see [the profile and assignment guide](docs/archetype-operation.md). Core now requires Data 0.6.0 or later. Physical recipes and scientific algorithms are unchanged by this release preparation.

# Release 0.3.0 — 15 October 2026

Geometry preparation, conversion, compilation, preflight, EnergyPlus execution and result artifacts. Raw engine artifacts keep their existing formats.

Libraries emit through Python's standard logging without configuring output.
Instrumented operations accept optional keyword-only `log_context`; identifiers
stay separate from scientific inputs, saved models and cache keys. INFO shows
major stages; DEBUG adds decisions and timing. Standalone commands support
`--log-level`, including `OFF`, where the package provides a command.

The EPSM application configures the combined stderr and optional DEBUG JSONL
output with `configure_logging`; `enabled=False` disables both destinations.
Existing callers and supported older collaborator signatures remain supported.
No new mandatory dependency is introduced by the logging implementation.

The coordinated release was requested for manual review and local validation
because GitHub refused to start several hosted jobs due to account billing.
Hosted checks that did not run are not counted as passes. See the
[coordinated verification record](https://github.com/SB-Chalmers/epsm_development/blob/main/docs/logging-verification.md)
for exact tested revisions, executed checks and remaining limitations.
