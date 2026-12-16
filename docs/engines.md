# Simulation engines

Every simulation engine in EPSM has the same interface: a Core `Building` goes in,
a `SimulationResult` comes out. EnergyPlus ships with Core. epsm_rc registers
itself when it is installed. Code that runs buildings, such as the epsm facade's
`evaluate()`, picks an engine by name and never needs to know which one it has.

```python
from epsm_core import engine

rc = engine("rc")                          # needs epsm_rc installed
energyplus = engine("energyplus", energyplus="/path/to/energyplus")

for simulator in (rc, energyplus):
    readiness = simulator.check(building, weather="stockholm.epw")
    if readiness:
        result = simulator.run(building, weather="stockholm.epw")
    else:
        print(simulator.name, readiness.missing, readiness.unsupported)
```

The same verbs sit on the building itself:

```python
building.check("rc")                                # Readiness for RC
result = building.run(weather="stockholm.epw")      # RC is the default engine
result.table()                                      # annual results, one row
result.plot("monthly")                              # monthly heating, a Matplotlib Figure
result.export("result.xlsx")                        # .json, .csv or .xlsx
```

Results follow the handbook's results shape: `table()`, `to_dataframe()` (one row
per hour), `plot(kind)` and `export(path)`, plus `to_dict()`/`from_dict()` for the
[published format](schemas.md). Tables and plots need `pip install "epsm_core[results]"`.

`building.run()` uses RC when no engine is named, with RC's registered default
settings (`engine("rc").assumptions` lists them). Pass `engine="energyplus"` for
EnergyPlus. Without epsm_rc installed, the default fails with a message that says
to install it or to pass `engine="energyplus"`.

## The interface

| Member | What it does |
| --- | --- |
| `name` | The engine's name: `"energyplus"` or `"epsm_rc"` |
| `assumptions` | Plain-language modelling assumptions as configured, one per line, for reporting with results |
| `check(building, *, weather=None)` | Returns a `Readiness`: missing inputs and unsupported features. Never runs a simulation |
| `run(building, *, weather, directory=None)` | Simulates one year and returns a `SimulationResult`. Refuses a building that `check` rejects |

`check` and `run` accept a `Building` or a `BuildingSnapshot` and never change it,
so each dated renovation state can be run as it is. Engine options, such as the
EnergyPlus executable or RC settings, are given once to `engine(name, **options)`.

`SimulationResult` is the same for every engine: hourly arrays in kWh (raw signals
keep their native units), annual scalars, units, diagnostics and artifact paths.
FVP, heating delivery and PV are added by the shared `apply_delivery` step, so they
agree between engines by construction.

`EnergyPlusEngine.run` writes to a new temporary directory when `directory` is not
given, and keeps it so the result's artifact paths stay valid.

## Names

`engine()` accepts `"energyplus"`, `"epsm_rc"` and the short form `"rc"`.
`available_engines()` lists the engines that can be created in the current
environment. An unknown name raises `ValueError` naming what is installed.

## Adding an engine

An engine package exposes a factory that takes keyword options and returns an
object with the members above, and registers it under the `epsm_core.engines`
entry-point group:

```toml
[project.entry-points."epsm_core.engines"]
epsm_rc = "epsm_rc.engine:RCEngine"
```

Core checks the returned object against the `epsm_core.Engine` protocol. The
pattern follows xarray's backend entry points: the core package defines the
interface and finds implementations through package metadata, without importing
them.

## Readiness parity

A building that is ready for EnergyPlus should be ready for every other engine.
`epsm_core.parity.readiness_gaps(reference, other)` checks this on
`parity_buildings()`, a set of buildings that each add one feature engines differ
on: context and facade shading, measured windows, basements, cold and conditioned attics, zoning,
detached unconditioned parts, separately operated zones, FVP and PV. Each gap is
returned together with the documented exception that explains it, if there is one.
Core's tests run the check against Core's own record of RC's limits. epsm_rc's
tests run it against the installed `RCEngine`. A gap with no documented exception
fails both.

### Documented exceptions

These are the cases RC refuses while EnergyPlus accepts them
(`epsm_core.parity.READINESS_EXCEPTIONS`).

| Case | Status | Why |
| --- | --- | --- |
| 5R1C with an unconditioned basement, separately operated zones or an unconditioned part | Permanent | The legacy 5R1C model has one zone. The default ISO 52016-1 network runs these buildings |
| Unconditioned basement with faces to outdoor air | Planned | RC's basement zone has ground and house boundaries only |
| ISO 13370 periodic ground method with a basement under several parts | Permanent (epsm_rc#104) | The default conductance multiplier runs these buildings |
| Context shading | Needs epsm_rc 0.8.3 | Reported by Core only when no such release is installed |
| Overhangs, reveals and balconies | Needs epsm_rc 0.12.1 / 0.13.0 | Reported by Core only when no such release is installed |
| Detached unconditioned parts, unconditioned basements, measured windows, conditioned attics | Needs epsm_rc 0.14.0 | Run on RC dev; Core keeps its message until that release |

Apartment zoning and attached unconditioned parts are refused by Core for both
engines, so they are not exceptions. Detailed HVAC is Phase 2 for both.
