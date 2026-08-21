"""
Observations package.

OBSERVATION is a distinct taxonomy category from GROUND TRUTH (design doc
Section E.0): an observation is what a sensor *reported*, not what is
physically true. Unlike ground_truth/, this package is NOT hidden -- its
contents are exactly what api/routers/observations_router.py is meant to
expose. The isolation that matters here is the opposite direction from
ground_truth/: this package must never contain or expose a hidden-truth
field (actual_fill_pct, actual_fill_kg, actual_sensor_condition, etc.),
not that it must be kept away from routers.
"""
