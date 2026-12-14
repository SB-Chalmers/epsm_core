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
