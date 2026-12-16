# EPSM Core

<!-- EPSM introduction: Pocket CAD -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/welcome/epsm_core-dark.png">
  <img src="docs/assets/welcome/epsm_core.png" width="160" height="160" alt="EPSM Core — Physical building geometry: the same open cell with its base active.">
</picture>

Start with a building. EPSM Core helps you author its physical geometry, inspect
material quantities and record renovation states. It supplies the shared building
model used across EPSM and runs EnergyPlus simulations when you are ready.

**[Explore the EPSM platform →](https://github.com/SB-Chalmers/epsm/blob/main/docs/platform.md)**
<!-- /EPSM introduction -->

[![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088FF?logo=githubactions&logoColor=white)](https://github.com/SB-Chalmers/epsm_core/actions/workflows/ci.yml) [![Releases](https://img.shields.io/badge/releases-GitHub-181717?logo=github&logoColor=white)](https://github.com/SB-Chalmers/epsm_core/releases) [![Issues](https://img.shields.io/badge/issues-GitHub-181717?logo=github&logoColor=white)](https://github.com/SB-Chalmers/epsm_core/issues)

## Getting started

Requires Python 3.11+ and Git.

```sh
git clone https://github.com/SB-Chalmers/epsm_core.git
cd epsm_core
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install "epsm_data @ git+https://github.com/SB-Chalmers/epsm_data.git@main"
python -m pip install -e .
```

```python
from epsm_core import Building

building = Building(preset="illustrative-reference")
print(building.check("energyplus"))        # what is missing, if anything
print(building.quantities().by_material())

result = building.run(weather="weather.epw", engine="energyplus")
result.table()                             # annual results; result.plot("monthly")
```

The preset contains illustrative teaching inputs. For a simulation, supply your
own building assumptions, a local EPW and an EnergyPlus 24.2 installation, or
install epsm_rc. `building.run()` uses the RC engine (`engine="rc"`) unless you
name another, so the example passes `engine="energyplus"` explicitly.

| Feature | Extra | External prerequisite |
| --- | --- | --- |
| Building authoring, quantities, schemas | none | none |
| Roof straight skeletons | `geometry` | none |
| GIS footprints | `gis` | none |
| PV yield | `pv` | none |
| Result tables and plots | `results` | none |
| EnergyPlus runs | none | EnergyPlus 24.2.0, the official re-release, build 94a887817b (`ENERGYPLUS_EXE`) |
| API reference build | `docs` | none |
Interactive browser and notebook display uses the separate `epsm_viewer` package.

Two official builds report EnergyPlus version 24.2.0: the original release and a
re-release with two bug fixes ([v24.2.0a](https://github.com/NatLabRockies/EnergyPlus/releases/tag/v24.2.0a),
build 94a887817b). Core is tested with the re-release, which the EnergyPlus team
recommends; `energyplus --version` shows the build.

For material-backed U-value assumptions, use the explicit
[`solve_element_insulation` / `Building.assign_element_u_value` operations](docs/physical-building.md#authoring-an-opaque-u-value-through-actual-layer-thickness).
They solve a selected layer depth without replacing its actual materials.

## Documentation

- [Detailed guide](docs/guide.md)
- [Physical building authoring](docs/physical-building.md)
- [A staged renovation of one house](docs/staged-renovation.md): offsets, heated basements,
  existing equipment and dated steps on one example
- [Notebook lessons](demo/README.md)
- [Usage and simulation](docs/usage.md)
- [API guide](docs/api.md) and the Sphinx API reference
  (`python -m sphinx -W -b html docs/reference build/reference`)
- [Simulation engines](docs/engines.md)
- [Data formats and JSON Schemas](docs/schemas.md)

## How to cite

If you use EPSM Core in research, please cite the version you used. GitHub's
"Cite this repository" button gives the reference from [CITATION.cff](CITATION.cff).

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to make a change. Researchers outside
the core team who want to contribute: see
[Contributing as an outside researcher](https://github.com/SB-Chalmers/epsm_development/blob/main/docs/contributing-for-researchers.md).

## License

[MIT](LICENSE).

## People and support

Developed at Chalmers University of Technology as part of the EPSM research platform.

**Funding**: Swedish Energy Agency (Project ID: P2024-04053)

**Partners**:

- Lindholmen Science Park AB
- Sinom AB
- Stiftelsen Chalmers Industriteknik

**Team**:

- **Lead Developer**: Sanjay Somanath
- **Principal Investigator**: Alexander Hollberg
- **Contributors**: Yinan Yu, Dag Wästberg

<p align="center">
  <img src="docs/assets/welcome/logos.png" width="100%" alt="Chalmers University of Technology, Chalmers Industriteknik, Sinom, Lindholmen Science Park and Swedish Energy Agency logos">
</p>
