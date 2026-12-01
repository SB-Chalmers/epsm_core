# Opt-in context shadow recovery

EnergyPlus PolygonClipping can exhaust its 1,000,000-figure workspace even for
valid building geometry. Repeated context facade projections produce many
shadow polygons. A smaller context radius can leave the responsible geometry
inside the remaining scene. This policy retains the context radius and first
simplifies only the neighbours' shading footprints. Only if that is not enough
does a last candidate drop neighbours that rise less than 5° above the horizon.

## Usage and scope

```python
result = runner.run(building, "output/new-run", recover_context_shadows=True)
```

The default is `False`. Enabling this option authorizes an approximate shading
model, not an exception to warning acceptance. It does not enable PixelCounting,
change the shadow workspace, reduce context radius, modify thermal target
geometry, or change neighbour heights/base elevations, weather or systems.

The runner first executes the original scene. Only an isolated
`SHADOW_COMPLEXITY_LIMIT`, with zero process error, severe/fatal errors or other
unapproved warning categories, permits a retry. It then tries up to three
candidates in order, stopping at the first fully validated success:

1. `context-1m`: neighbour footprints simplified at a 1 m tolerance.
2. `context-2m`: neighbour footprints simplified at a 2 m tolerance.
3. `context-angle-5`: neighbours that rise less than 5° above the horizon from
   the target are dropped; kept neighbours stay exact (see
   [low obstructions](#last-candidate-low-obstructions)).

Each candidate is generated from the original scene, never from the previous retry.
The existing small-cap context cleanup still runs independently during compilation.

## Geometry safeguards

Shapely topology-preserving simplification is applied to outer rings only.
Courtyard coordinates stay exact. A footprint remains unchanged if its
symmetric-difference area exceeds 10% of the original area, its measured boundary
Hausdorff displacement exceeds the requested tolerance, or it becomes invalid.
Symmetric difference measures both removed and added area, not just net area.

After simplifying, Core compares original and proposed boundary contact sets
for each footprint against the target and every other context footprint. A
simplified footprint that changes a contact or introduces a plan overlap above
1e-8 m² is put back to its exact outline (disposition `retained_contact`), and
the check repeats until no footprint changes, because putting one back can affect
a pair already checked. The rest of the scene stays simplified. This matters
because neighbours usually sit close to the target (0.1 m clearance), so one
unsafe neighbour used to discard the whole candidate. A candidate is skipped only
when no footprint is left simplified; the audit records `reverted_footprints`.
This protects shared-wall evidence; it does not qualify the new shadow approximation.
Unchanged or unsafe candidates skip engine execution. Normal compiler shell,
face and emission proofs and engine/SQL validation remain mandatory. Mixed
failures stop immediately; exhausted retries remain rejected.

## Last candidate: low obstructions

If the simplified scenes still exceed the PolygonClipping capacity,
`prune_low_obstructions` drops every neighbour whose obstruction angle,
`atan(height / distance)` from the nearest point of the target footprint to the
neighbour's nearest footprint, is below `MIN_OBSTRUCTION_ANGLE_DEG = 5.0`. Such a
neighbour can only shade the target when the sun is lower than 5°, when beam
irradiance is small. Kept neighbours are unchanged. The candidate is skipped when
no neighbour is below the angle. The audit records method `obstruction_angle`,
the angle, the context radius, kept and dropped counts and each dropped
neighbour's identifier and angle.

The failure that motivated this (#91) was a small single-family house with 105
neighbours: it ran with the 16 or 32 nearest and failed with 64 or all 105, so
the cause was the number of neighbours rather than one footprint. Keeping only
neighbours at or above 5° (21 of 105) passes. On 20 accepted houses (five of each
building type, 40–97 neighbours) dropping neighbours below 5° changed annual
heating demand by 0.00 to −0.09 %.

## Artifacts and scientific interpretation

Every attempted model, input specification, compilation report, process log and
result/diagnostic receipt remains in `shadow-recovery/original`,
`shadow-recovery/context-1m`, `shadow-recovery/context-2m` or
`shadow-recovery/context-angle-5`. Root-level artifacts
are copies of the selected successful attempt, or the last failed attempt. Root
`result.json` is written only after a fully validated success; it binds the actual
candidate model's run identity. Returned artifact paths point to the promoted
files. Existing output directories must still be empty.

`shadow-recovery.json` and `diagnostics.shadow_recovery` record policy
`context-shadow-simplification-1`, each attempt's identity/disposition, selected
attempt, and whether an approximation was used. Simplification metadata
records source/prepared rings, per-footprint areas, exchanged-area fractions,
boundary displacements and footprints retained for contact; obstruction-angle
metadata records the dropped neighbours. `sensitivity_review_required=True` marks a selected
approximation, including failed candidates. A successful original run sets it
False. The timeout is per engine attempt; enabling recovery may launch four
annual simulations, and all artifact copies increase disk use.

A successful simulation is not an archetype or calibration qualification.
Simplification can remove real balconies or other projections, and a small
annual heating difference does not establish hourly solar or cooling accuracy.
Review sensitivity before combining recovered runs with strict cohort results.

## Local evidence, 2026-10-05

Two retained national-sample failures were replayed at 100 m with context-only
0.5 m, 1 m and 2 m simplification and unchanged engine capacity. At 0.5 m both
still failed; at 1 m the first passed and the second failed; at 2 m both passed.
All successful runs had zero warnings and passed annual output validation.

Relative to successful unsimplified 100 m GPU/PixelCounting runs (512 resolution),
annual space-heating demand changed by -0.003331% for building `5619fdfd` at 1 m,
and -0.004814% for building `90285664` at 2 m. In the latter scene, context shading
faces fell from 473 to 114. Maximum individual footprint exchanged area approached
10%, despite the small annual heating differences. GPU resolution convergence
and broader-cohort shading accuracy remain unqualified. These observations
support an opt-in recovery policy rather than a universal geometry default.

The workflow retains original receipts and isolated replay evidence under
`output/national-mf-se02-random-baseline-2026-10-05-v2-roof-weather/geometry-review/`
including `aggressive-context-simplification-probe.json`. Frozen campaign totals
and calibration results are not rewritten by this Core change.
