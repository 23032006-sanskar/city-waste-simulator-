"""
Ground-truth package.

ARCHITECTURAL ISOLATION (design doc Section E.0, Rule 3; Phase 2 review F2):
Nothing in this package is ever imported by anything under api/. This is
enforced structurally, not just by convention -- api/routers/bins_router.py
and api/routers/trucks_router.py have no import of this package anywhere
in their source, and tests/test_phase2.py includes a static-analysis test
that checks this directly.

Phase 2 scope: BinGroundTruth (data holder) + GroundTruthStore (seeded at
startup, in-memory, read-accessible only to code that explicitly imports
this package -- which, in Phase 2, is nothing outside of this package's
own tests). No engine reads or writes this store in Phase 2.
"""
