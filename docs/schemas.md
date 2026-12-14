# Data formats and JSON Schemas

Tools that don't import Core, such as EPSM Studio, Workflows and scripts in other
languages, read saved buildings and results through published JSON Schemas. Each
Core release attaches them as release files, next to the output-capability files.

| File | Describes | Written by |
| --- | --- | --- |
| `building.schema.json` | A saved building, `epsm.building/8` to `epsm.building/10` | `building.snapshot().to_dict()` |
| `simulation-result.schema.json` | One engine run, `epsm.simulation_result/1` | `result.to_dict()` |
| `scene.schema.json` | Geometry handover, `epsm.scene/1` | `building.scene()` |
| `building-spec.schema.json` | The complete engine input | `BuildingSpec.model_json_schema()` |

Write them locally with `epsm-core schemas <directory>`, or get them in Python from
`epsm_core.schemas.building_schema()` and `simulation_result_schema()`.

```python
import json
from epsm_core import SimulationResult
from epsm_core.schemas import simulation_result_schema, validate

data = result.to_dict()              # plain JSON: lists, numbers and strings
validate(data, simulation_result_schema())
json.dump(data, open("result.json", "w"))
same = SimulationResult.from_dict(json.load(open("result.json")))
```

## Saved buildings

The geometry, facade, operation, context, provenance, zone and HVAC sections use
the same models Core validates on input, so the schema and Core cannot drift apart.
Each element carries its identity, role, boundary, area and installed construction.
Constructions, materials and construction sets belong to epsm_data and are described
as objects; Data checks them when a building is loaded. Snapshots only move to a new
schema number when they carry something new: installations give `epsm.building/9`,
a construction year gives `epsm.building/10`. Ordered renovation history
(`lineage_to_dict()`) holds a saved building before and after each step, and both
match `building.schema.json`.

## Results

`SimulationResult.to_dict()` is the same for every engine. Hourly series are lists of
numbers in the units given in `units` (energy in kWh). A value that was not finite is
written as null and read back as NaN. `time_axis` holds local-standard-time hour
starts such as `2023-01-01T00`. Diagnostics are converted to plain JSON.

Core's tests validate the parity buildings, renovated and dated buildings, and real
EnergyPlus and RC results against these schemas.
