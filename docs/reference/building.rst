Buildings and weather
=====================

A ``Building`` is edited step by step, checked, and run. ``snapshot()`` fixes
one state; renovation returns a new building with a dated stage.

.. autoclass:: epsm_core.Building
   :members: empty, from_footprint, check, run, readiness, renovate, stages, snapshot, from_snapshot, copy, quantities, scene, lineage_to_dict, restore_lineage

.. autoclass:: epsm_core.Readiness
   :members: ready, require, to_dict

.. autoclass:: epsm_core.BuildingSnapshot
   :members: to_building, to_dict

.. autoclass:: epsm_core.building.RenovationStage

.. autoclass:: epsm_core.Weather
   :members: from_epw, validate

.. autoclass:: epsm_core.Footprint
   :members: rectangle
