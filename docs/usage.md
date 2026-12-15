# Usage

Install Python 3.11+ and the package. The optional geometry extra supplies the straight-skeleton backend used by hip roofs and experimental apartments.

```sh
python -m pip install -e '.[dev,geometry]'
```

Put local EPWs in `data/weather/`. EPSM does not download weather or discover material assumptions. Select `BuildingBuilder(building_use="residential")` to load the bundled, version-pinned Sveby residential normal-use specification. `BuildingBuilder()` supplies no operational profile. For simulation, supply an EnergyPlus 24.2 executable and its adjacent `Energy+.schema.epJSON`.

## Default residential operations

`BuildingBuilder(building_use="residential")` selects Sveby *Brukarindata bostader* 2.0. The stored profile supplies residential setpoints, occupancy, internal gains, annual DHW, common-space temperature, the fallback solar-shading factor and minimum mechanical outdoor air. Physical inputs—including weather, envelope constructions, ventilation topology, leakage and heat-recovery performance—remain explicit.

```python
from epsm_data.profiles import select_operating_profile
from epsm_core.builder import BuildingBuilder

definition = select_operating_profile("multi_family", version="2.0")
print(definition.profile_id)
builder = BuildingBuilder(building_use="residential")  # selects that profile
```

Sveby specifies occupancy by apartment size rather than one universal density. Until apartment counts and Atemp are supplied, the selected residential profile uses the separately labelled EPSM density fallback. Inspect `definition.values["model_completion_defaults"]` to identify such model-completion assumptions. Monthly DHW/electricity profiles, kitchen boost flow and the post-simulation window-airing correction are retained in the stored source profile but are not silently approximated by the current compiler.

## Start with geometry

![Workflow from known footprint and storeys through geometry inspection to a complete building specification and simulation.](figures/workflow.svg)

*Geometry inspection comes before weather, constructions and operations are needed. [Editable flowchart](figures/workflow.mmd).*

These display examples need the separately built `epsm_viewer` Python wheel;
install it using the [viewer guide](viewer-migration.md). Core's `.scene()` data
methods remain usable without that optional package.

```sh
python examples/geometry.py --shape rectangle --zoning per_storey --headless
python examples/geometry.py --shape courtyard --zoning perimeter_core --headless
python examples/geometry.py --shape wings --zoning perimeter_core --headless
python examples/context.py --preset custom
python examples/context.py --preset rural
python examples/context.py --preset urban_lowrise_dense
python examples/context.py --preset urban_highrise_dense
```

These commands save inspection artifacts beneath `output/`. Omit `--headless` on the geometry example to keep its browser preview open. Context examples save JSON neighbours and a viewer without starting a lasting server.

To open a saved context viewer, serve its generated assets locally, then visit `http://127.0.0.1:8000/`. Opening `index.html` directly as a file prevents the browser from fetching the model.

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory output/context/viewer
```

![Geometry viewer showing the complete high-rise context, the target building and cutaway controls.](figures/viewer-controls.png)

*Retained geometry-only preview from the earlier Core viewer: a 30 × 20 m, three-storey target with 25 synthetic high-rise neighbours. The target is beige; context is grey. No simulation has been run for this screenshot. The 20 October 2026 extraction moves display to epsm_viewer; this image is not verification of the extracted renderer.*

The viewer initially fits the complete context. Use **Focus building** to inspect the target and **Fit context** to return to the surroundings. **Building cutaway** starts off; enable it to remove target surfaces above the chosen elevation. Cutaway, building opacity, roof visibility and storey isolation leave context buildings complete. Neighbour surfaces stay opaque so their roof caps are unambiguous. Click a surface to inspect its vertices, identity and available metadata; geometry-only previews have no assigned material layers.

If an older saved viewer shows open-topped neighbours, regenerate the scene and
Viewer bundle and reload the page. Historical Core viewer assets applied the
target-height clipping plane to neighbours as well, hiding existing roof caps.
That was a display issue; it did not remove simulation shading surfaces.
Deliberate cutaways do not create artificial closing faces.

## Describe a building and simulate

The building example supplies explicitly labelled demonstration constructions and operations. Replace them with known properties or a caller-owned assumption profile for production use.

```sh
python examples/building.py data/weather/SWE_VG_Gothenburg-Landvetter.AP.025260_TMYx.2004-2018.epw output/building.json
epsm-core validate output/building.json
epsm-core schema > output/building-schema.json
epsm-core output-capabilities output/capabilities
epsm-core --energyplus /path/to/energyplus compile output/building.json output/model
epsm-core --energyplus /path/to/energyplus run output/building.json output/run
```

`output-capabilities` writes `output-capabilities-energyplus.json`: every output
Core describes, with its label, description, unit and the condition under which it
is available. It needs no building or engine. Compile/run destinations must be empty. Use a new destination for another run. Validate checks the input contract; compile additionally checks the generated physical surfaces and EnergyPlus schema; run performs engine and result validation.

To inspect the compiled surfaces, install the separate Viewer wheel in the same
Python environment using the [viewer guide](viewer-migration.md#install-optional-display-tools).
Read the compilation artifacts explicitly, export Core scene data, then write a
static Viewer bundle:

```python
import json
from pathlib import Path
from epsm_core.scene import scene_data
from epsm_viewer import write_scene

compiled = Path("output/model")
model = json.loads((compiled / "model.epJSON").read_text())
saved_report = json.loads((compiled / "compilation.json").read_text())
report = json.loads(saved_report["report_json"])
scene = scene_data(model, report)
write_scene(scene, directory="output/model-viewer")
```

Serve the bundle locally and open `http://127.0.0.1:8000/`:

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory output/model-viewer
```

The Python workflow is: construct known footprint/storeys, inspect facade IDs, specify aggregate window/glazing/shading assumptions, choose roof and zoning, add context, preview, then attach constructions/weather/operations in `BuildingSpec` and simulate. See [API examples](api.md) and [feature limits](geometry.md).

## Batch use

Use per-storey zoning as the economical baseline. Select perimeter/core explicitly for facade-oriented subdivision. If uninterrupted case processing is required, request `on_failure="per_storey"` and retain the substitution diagnostics. A fallback result is not evidence for the failed geometry method.

Synthetic contexts are generated once before compilation, then can be saved, inspected and reused. Real neighbours should come from caller-supplied footprints/heights. `DistrictPlan` resolves neighbours for independent target simulations in a shared metric coordinate frame; it does not couple their HVAC or indoor temperatures.

Study orchestration, persistence, national data ingestion and statistical analysis belong in `epsm_workflows`. Keep their outputs outside the active package source tree.

## Development checks

```sh
python -m pytest tests/core
ruff check src tests examples
```

EnergyPlus integration tests use `ENERGYPLUS_EXE` or the documented local fixture location and the Gothenburg EPW in `data/weather/`. They skip when the executable is unavailable. The geometry corpus is self-contained under `tests/fixtures/footprints/`. Viewer server tests require permission to bind a loopback port.

## Rebuild documentation figures

Figures are committed under `docs/figures/` so a checkout displays them immediately. Geometry figures use current resolved surfaces; sensitivity plots use the small adjacent [retained dataset](figures/geometry-sensitivity-data.json), including run IDs, source hash, climate identifiers and assumptions. They do not read historical result directories. SVG flowcharts display without a Mermaid extension.

```sh
python -m pip install matplotlib
python docs/figures/geometry_partitions.py
python docs/figures/plot_roof_facade.py
python docs/figures/plot_geometry_sensitivity.py
```

To regenerate screenshots, install the Viewer wheel and Puppeteer under ignored
`output/`. The capture script exports fresh Core scenes, writes bundles through
`epsm_viewer`, checks that all four presets render without browser errors, and
writes its check results beneath `output/validation/`. Detailed control behavior
is tested in the Viewer repository.

```sh
npm install --prefix output/docs-tools puppeteer
node docs/figures/capture_viewers.mjs
```

`EPSM_PYTHON`, `EPSM_PUPPETEER_MODULE` and `EPSM_BROWSER_EXECUTABLE` optionally select an existing Python, Puppeteer module or Chromium executable. Screenshot capture requires a loopback listener and a browser process. It does not require EnergyPlus.

To edit and render the flowcharts:

```sh
npm install --prefix output/docs-tools @mermaid-js/mermaid-cli
output/docs-tools/node_modules/.bin/mmdc -i docs/figures/workflow.mmd -o docs/figures/workflow.svg -t neutral -b transparent
output/docs-tools/node_modules/.bin/mmdc -i docs/figures/geometry-pipeline.mmd -o docs/figures/geometry-pipeline.svg -t neutral -b transparent
```
