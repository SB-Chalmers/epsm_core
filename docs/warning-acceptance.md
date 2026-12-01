# EnergyPlus warnings and EPSM acceptance

`EnergyPlusRunner.run` uses two-stage diagnostic acceptance (`evidence-2`).
Known, bounded EnergyPlus 24.2 psychrometric warnings may proceed to output
validation. They become **accepted with warnings** only after that validation
passes. Other unapproved warnings, unsuccessful engine execution, severe/fatal
errors, geometry concerns, compromised shadow calculations and invalid outputs
continue to reject the run. Original warnings are retained in `diagnostics.json`
and the final result receipt.

## Why this replaces blanket rejection

The former `strict-1` runner rejected every unapproved warning before reading
SQL results. Its catch-all `ENERGYPLUS_NUMERICAL_FAILURE` label implied numerical
failure even when EnergyPlus had completed successfully. A review of the same
200-building national MF SE.02 baseline found 57 such policy rejections:

| Disjoint group | Buildings |
| --- | ---: |
| Internal wet-bulb iteration temperature warning only | 40 |
| Wet-bulb iteration-limit warning, including two also reporting temperature warnings | 4 |
| Small surface areas | 10 |
| Zone not fully enclosed | 1 |
| Shadow-overlap capacity exceeded | 2 |

All 57 reached successful engine completion without severe/fatal errors. Their
retained SQL outputs passed full-calendar, hourly/annual energy and geometry-total
reconciliation. This established that the rejection label alone was insufficient
proof of an invalid annual-heating prediction; it did not qualify all geometry
or shading assumptions.

All 42 temperature-range warnings name `PsyTwbFnTdbWPb`: 40 have one annual
occurrence, one has two and one has three. EnergyPlus passes its internal wet-bulb
estimate into `PsyPsatFnTemp` during iteration. An out-of-range estimate is not a
zone temperature. The saturation-pressure function bounds below-range values
and the wet-bulb routine can continue to converge. A wet-bulb iteration-limit
warning is different: the local solve exhausted 100 iterations and returns its
final estimate, limited above by the input dry-bulb temperature.

Reference: [EnergyPlus 24.2 psychrometric implementation](https://github.com/NREL/EnergyPlus/blob/v24.2.0/src/EnergyPlus/Psychrometrics.cc),
particularly `PsyTwbFnTdbWPb_raw` and `PsyPsatFnTemp_raw`.

Six warning cases were tested at 12 instead of six timesteps per hour: all four
near-freezing iteration-limit cases, the largest temperature excursion, and the
highest recurrence count. Annual heating changed by at most **0.008883%**; a clean
control changed by **0.012086%**. Some warnings persisted, while reported timestep
wet-bulb outputs remained within ordinary weather ranges. This supports a narrow
annual-heating disposition, not a general exception for convergence warnings.

### Version 2 (Core 0.11.0, #94)

A full-stock rerun on Core 0.10.0 with actual-year SMHI weather found runs that
the version 1 limits still rejected: 84 runs on 28 buildings with more than five
temperature excursions (one house had seven, with internal estimates of −118 to
−147°C), and 45 runs on 15 buildings with an iteration-limit warning whose final
wet bulb was not near zero (for example 4.58°C → 2.43°C at w = 0.0019 kg/kg and
101,243 Pa). All were ideal-loads models without humidity control.

The −147°C values are the internal wet-bulb iteration estimates described above,
not temperatures of a zone, node or ventilation stream; the final review below
still requires every reported zone temperature to lie inside the psychrometric
domain. The 2.43°C result is a physical wet bulb for its input: version 1's
±0.5°C bound only reflected that the earlier audited cases sat near freezing.
Two rejected runs rerun at 12 and 20 timesteps per hour kept their warnings and
changed annual heating by under 0.03%, so version 2 widens the evidence rather
than changing model inputs. Both cases are reproducible from
`tests/core/fixtures/failures/` (`psychro-temperature-range`, `psychro-wetbulb`)
with `reproduce.py`; they fail only on their actual-year weather and are accepted
on public TMYx files.

## Eligibility before output validation

The default review (`psychrometric-annual-heating-2`) requires:

- EnergyPlus **24.2**, process return code zero, a successful-completion marker,
  and no severe/fatal messages.
- Ideal-loads systems with both humidification and dehumidification control set
  to `None`. Humidity-controlled systems are outside this review.
- Every otherwise-unapproved message must match one of the two cases below;
  mixed unknown, geometry or general HVAC-convergence warnings are rejected.
- Detailed evidence identifying the `ANNUAL` environment, with no recorded
  warmup or sizing occurrences.

| Reviewed message | Additional evidence | Annual occurrence limit |
| --- | --- | ---: |
| `Temperature out of range [-100. to 200.] (PsyPsatFnTemp)` | All reported callers are exactly `PsyTwbFnTdbWPb`. | 20 |
| `WetBulb not converged after 101/max iterations(PsyTwbFnTdbWPb)` | Detailed dry bulb 0–10°C, humidity ratio 0–0.01 kg/kg, pressure 31,000–120,000 Pa, final wet bulb a physical wet bulb for the input: at most the dry bulb (+0.01 K) and no more than 15 K below it. | 3 |

The limits bound the audited evidence: version 1 allowed 5 excursions and 1
iteration-limit event with a final wet bulb within ±0.5°C, from the observed
five excursions in a finer-timestep variant; version 2 raised them after the
re-audit described above. The applied version and limits are recorded in each
run's `warning_review` metadata. They are engineering review limits,
not universal scientific guarantees. Missing detailed context, other callers,
other engine versions, or counts above these limits retain rejection.

The initial `101 iterations` warning and recurring `max iterations` summary
represent one warning family. The parser now merges them, retaining both source
texts and the recurring total. This fixes double-counting the initial example
and its summary without merging unrelated convergence warnings.

## Closed attics with approximate view factors

EnergyPlus approximates interior view factors in a zone with many facets and then
enforces reciprocity. In a large triangulated cold attic the enforced tolerance can
exceed its 0.001 guideline although the shell is closed, and EnergyPlus reports
`FixViewFactors: View factors not complete`. Rule `attic-view-factor-reciprocity-1`
accepts that warning only when:

- every otherwise-unapproved message is this warning, with no severe or fatal
  messages and a zero return code;
- the zone is a generated attic space (`_ATTIC_` in its name);
- the reciprocity tolerance is at most **0.02**; and
- the row sum is within **0.5 %** of its ideal value (the surface count).

Other zones, larger tolerances and mixed warnings are still rejected. The rule relies
on the shell being closed. Core checks that before simulation with the same 1 cm
vertex tolerance as EnergyPlus (see [geometry](geometry.md#closure-at-the-engine-tolerance)),
so an open attic fails at compile time and never reaches this review. The attic is
unconditioned, so the approximation reaches heating only through the attic's radiant
exchange. Accepted messages gain `exception_rule.identifier =
"attic_view_factor_reciprocity"` and the run records `attic_view_factor_review`.

## Validation and final disposition

Eligibility sets `warning_review_pending=True`; it never means acceptance.
The runner then uses the existing `read_results` checks: expected outputs, exact
8760/8784-hour calendar, finite hourly values, reconciled hourly/annual energy,
and agreement between engine and compiler geometry totals.

Final review additionally requires finite hourly outputs, nonnegative hourly
space-heating demand, and reported temperatures for every modeled zone strictly
inside the psychrometric domain of −100 to 200°C. These domain checks detect
invalid final states; they do not establish comfort or building-specific physical
accuracy.

After validation, every reviewed message retains its original text, count and
category, and gains `disposition="accepted_with_warning"` with a versioned
`exception_rule`. The run gains `disposition="accepted_with_warnings"` and
`warning_review` metadata containing limits, validation evidence and scope.
`result.json` is still written last, after delivery and PV accounting succeeds.

The scope is **annual space-heating demand**. Cooling, humidity control and
latent-load accuracy are explicitly unqualified by this rule. A warning-accepted
result must not be presented as validating those applications. Routine completion
and small timestep sensitivity also do not validate site weather or archetype
accuracy against measurements.

## API and strict opt-out

Default behavior:

```python
result = runner.run(building, "output/fresh-run")
print(result.diagnostics.get("disposition"))
print(result.diagnostics.get("warning_review"))
```

Require warning-strict acceptance when appropriate:

```python
result = runner.run(
    building,
    "output/fresh-strict-run",
    review_psychrometric_warnings=False,
)
```

`error_diagnostics` remains a strict parser without result evidence: calling it
alone does not approve these warnings. Explicit existing `WarningRule` exceptions
continue to work under their original engine/condition/count requirements.
Generic convergence failures cannot be waived by a broad rule. The runner's
specific post-validation review is distinct from such blanket exceptions.

Unapproved warning-only cases now receive `WARNING_POLICY_REJECTION` rather than
the catch-all numerical-failure code. A zone that does not converge within the
warm-up limit (`CheckWarmupConvergence ... did not converge after N warmup days`) is
categorized `warmup_convergence_failure` and receives `WARMUP_CONVERGENCE_FAILURE`;
raise `CompilerSettings.maximum_number_of_warmup_days` to rerun it. Other hard
convergence/process failures retain `ENERGYPLUS_NUMERICAL_FAILURE`; geometry and
shadow failures retain their own categories. `not fully enclosed` is now recognized as
invalid geometry. Since Core 0.11.0 the compiler also replays the engine's enclosure
test, so such a zone normally fails as `GEOMETRY_INVARIANT_FAILURE` before EnergyPlus
runs, naming the open edge.

## Signal kills, timeouts and model size

A run that did not end on its own is an environment failure, not a model fault, and
receives `EXTERNAL_ENVIRONMENT_FAILURE`:

- **Signal kills.** A negative EnergyPlus return code means the process was stopped by
  a signal, typically `SIGKILL` from an out-of-memory killer. `diagnostics.json`
  records `failure: "signal"`, the raw `process_returncode` (for example `-9`) and
  `terminating_signal` (for example `"SIGKILL"`). Retry with more memory or fewer runs
  in parallel.
- **Timeouts.** A run that exceeds `timeout_seconds` records `failure: "timeout"` and
  the limit it hit.

Both also record `model_size`, which every compile report carries at
`report.data["model_size"]` before anything runs:

| Key | Counts |
| --- | --- |
| `zones` | `Zone` objects |
| `heat_transfer_surfaces` | `BuildingSurface:Detailed` objects |
| `fenestration_surfaces` | `FenestrationSurface:Detailed` objects |
| `shading_surfaces`, `shading_vertices` | Building, site and zone shading surfaces and their vertices |
| `kiva_foundations`, `kiva_floor_surfaces`, `kiva_floor_area_m2` | Kiva foundations and the plan area of the floors coupled to them (zero without Kiva) |

Shadow calculation time grows with shading and exterior surfaces, heat balance time
with zones and surfaces, and Kiva time and memory with ground-coupled floor area.
Batch runners can read these after `compile` and send the largest models to their own
jobs with fewer parallel runs and a longer timeout. Core does not set a size limit.

## Reproducibility and verification

This source change changes the compiler/campaign identity. Existing frozen study
receipts, metrics and old acceptance decisions are not modified or silently
reused. Prepare a new campaign to apply this policy to scientific results.
The 44-case recovery audit reads the retained outputs independently; it is not a
replacement for the old campaign's signed/frozen results.

Regression tests cover context/count/version bounds, recurring-message merging,
unknown and mixed warnings, humidity-control exclusion, incomplete engine runs,
invalid final temperatures and strict opt-out. Real-engine runner tests inject a
known warning into otherwise completed fixture logs solely to verify control-flow
ordering; separate fresh runs exercise actual warning-producing cohort models.

Local evidence from the 5 October 2026 national rerun is retained in the workflow
repository under `output/national-mf-se02-random-baseline-2026-10-05-v2-roof-weather/warning-policy-review`:
`assessment.json/html`, `output-audit.json`, `sensitivity.json`, source scripts,
`proposed-core-policy-verification.json`, and `core-runner-smoke.json`.
