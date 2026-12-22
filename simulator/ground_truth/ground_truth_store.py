"""
GroundTruthStore -- HIDDEN, in-memory.

Seeded once at startup from the "ground_truth" section of
config/bins_trucks_config.yaml. Nothing outside this package reads from
this store except the simulation engine (engines/simulation_engine.py),
which is simulator-internal, not an API router. No HTTP router imports
this module or reads it via app.state -- see api/routers/bins_router.py,
api/routers/trucks_router.py, and (Phase 3) api/routers/simulation_router.py,
none of which import the ground_truth package.

PHASE 3 ADDITION: this store now supports controlled mutation --
apply_tick_accumulation() and collect_bin() -- plus an append-only history
log. Both mutation methods are pure physical mechanisms: they compute a
new fill value from an explicitly-supplied elapsed time or reset to zero
on an explicit instruction. Neither method decides *when* to be called,
*which* bin to call it on, or *whether* the resulting state is desirable
-- that decision-making, if any, lives entirely in the caller (Phase 3's
caller is the deterministic tick loop / test harness, never an
intelligence process).
"""

from typing import Dict, List

from ground_truth.bin_ground_truth import BinGroundTruth, BinGroundTruthHistoryRecord


class GroundTruthStore:
    def __init__(self) -> None:
        self._bin_ground_truth: Dict[str, BinGroundTruth] = {}
        self._history: List[BinGroundTruthHistoryRecord] = []

    def seed_bin(self, ground_truth: BinGroundTruth) -> None:
        if ground_truth.bin_id in self._bin_ground_truth:
            raise ValueError(
                f"Duplicate ground truth seed for bin_id: {ground_truth.bin_id}"
            )
        self._bin_ground_truth[ground_truth.bin_id] = ground_truth

    def get_bin_ground_truth(self, bin_id: str) -> BinGroundTruth:
        return self._bin_ground_truth[bin_id]

    def list_bin_ground_truth(self) -> List[BinGroundTruth]:
        return list(self._bin_ground_truth.values())

    def has_bin(self, bin_id: str) -> bool:
        return bin_id in self._bin_ground_truth

    def apply_tick_accumulation(
        self, bin_id: str, capacity_kg: float, elapsed_minutes: float
    ) -> BinGroundTruth:
        """
        Physical waste-accumulation mechanism. Increases actual_fill_kg by
        (actual_fill_rate_pct_per_min / 100 * capacity_kg) per elapsed
        minute -- i.e. exactly "rate x elapsed time", using ONLY the
        already-configured actual_fill_rate_pct_per_min. No other formula,
        modifier, or time-of-day/day-of-week/festival/weather factor is
        applied here -- that is explicitly out of scope for Phase 3 (see
        Phase 3 spec Section 9).

        actual_fill_kg is treated as the authoritative physical quantity;
        actual_fill_pct is always derived from it via capacity_kg, so the
        two can never independently drift out of consistency. Both are
        clamped so the bin can never exceed 100% / capacity_kg.

        This method does not decide whether accumulation should happen --
        it is only ever invoked by the deterministic tick orchestration in
        engines/simulation_engine.py, once per bin per tick.
        """
        gt = self._bin_ground_truth[bin_id]

        delta_kg = (
            gt.actual_fill_rate_pct_per_min / 100.0
        ) * capacity_kg * elapsed_minutes

        new_fill_kg = gt.actual_fill_kg + delta_kg
        if new_fill_kg > capacity_kg:
            new_fill_kg = capacity_kg
        if new_fill_kg < 0:
            new_fill_kg = 0.0  # defensive; accumulation is never negative
            # in Phase 3, but this keeps the physical constraint airtight
            # regardless of future callers.

        new_fill_pct = (new_fill_kg / capacity_kg * 100.0) if capacity_kg > 0 else 0.0
        if new_fill_pct > 100.0:
            new_fill_pct = 100.0

        gt.actual_fill_kg = new_fill_kg
        gt.actual_fill_pct = new_fill_pct
        return gt

    def add_waste(
        self, bin_id: str, added_kg: float, capacity_kg: float
    ) -> BinGroundTruth:
        """Physical waste dump at a bin. Adds fill up to capacity; never goes over."""
        gt = self._bin_ground_truth[bin_id]
        new_fill_kg = gt.actual_fill_kg + float(added_kg)
        if new_fill_kg > capacity_kg:
            new_fill_kg = capacity_kg
        if new_fill_kg < 0:
            new_fill_kg = 0.0
        gt.actual_fill_kg = new_fill_kg
        gt.actual_fill_pct = (new_fill_kg / capacity_kg * 100.0) if capacity_kg > 0 else 0.0
        return gt

    def collect_bin(self, bin_id: str, sim_datetime_iso: str) -> BinGroundTruth:
        """
        Physical collection/reset mechanism. Sets actual_fill_kg and
        actual_fill_pct to 0, and actual_last_collected_time to the
        supplied simulation time. This method does not decide WHEN to
        collect, WHICH bin to collect, or whether collection is
        warranted -- it only performs the reset when explicitly told to,
        exactly per Phase 3 spec Section 5.
        """
        gt = self._bin_ground_truth[bin_id]
        gt.actual_fill_kg = 0.0
        gt.actual_fill_pct = 0.0
        gt.actual_last_collected_time = sim_datetime_iso
        return gt

    def record_history(self, tick_number: int, sim_datetime_iso: str) -> None:
        """
        Appends one BinGroundTruthHistoryRecord per currently-tracked bin,
        capturing tick_number, sim_datetime, bin_id, actual_fill_pct, and
        actual_fill_kg at the moment this is called. Intended to be called
        exactly once per tick, after accumulation has been applied to
        every bin for that tick.
        """
        for gt in self._bin_ground_truth.values():
            self._history.append(
                BinGroundTruthHistoryRecord(
                    tick_number=tick_number,
                    sim_datetime=sim_datetime_iso,
                    bin_id=gt.bin_id,
                    actual_fill_pct=gt.actual_fill_pct,
                    actual_fill_kg=gt.actual_fill_kg,
                )
            )

    def list_history(self) -> List[BinGroundTruthHistoryRecord]:
        return list(self._history)

    @classmethod
    def from_config(cls, config: dict) -> "GroundTruthStore":
        """
        Build a GroundTruthStore from the "ground_truth" section of the
        bins/trucks config. This is a SEPARATE loader from the one that
        builds BinPublic/TruckPublic objects -- the two never share a code
        path, even though they currently read from the same physical YAML
        file for seed-authoring convenience.
        """
        store = cls()
        ground_truth_section = config.get("ground_truth", {})
        for entry in ground_truth_section.get("bins", []):
            store.seed_bin(BinGroundTruth.from_config_entry(entry))
        return store
