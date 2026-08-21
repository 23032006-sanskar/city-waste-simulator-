"""
ObservationStore -- append-only, in-memory.

Holds Observation records in the order they were generated (chronological,
since observations are only ever appended during forward-moving simulation
ticks -- there is no mechanism to insert out of order).

This store intentionally does NOT rank, prioritize, deduplicate
intelligently, judge which observation is "correct", calculate confidence,
or classify sensor health. It supports exactly three read operations: all,
filtered by bin_id, and filtered by a since-timestamp -- because those are
the only filters the Phase 4 API contract (GET /observations?bin_id=&since=)
requires. Any smarter querying belongs to the intelligence system, which
will pull raw observations from here (via the API) and do its own
reasoning entirely outside this simulator.
"""

from typing import List, Optional

from observations.observation import Observation


class ObservationStore:
    def __init__(self) -> None:
        self._observations: List[Observation] = []

    def add(self, observation: Observation) -> None:
        self._observations.append(observation)

    def list_all(self) -> List[Observation]:
        return list(self._observations)

    def query(
        self, bin_id: Optional[str] = None, since: Optional[str] = None
    ) -> List[Observation]:
        """
        Returns observations matching the given filters, preserving
        chronological (insertion) order. bin_id is an exact match; since
        is an inclusive lower bound on the ISO timestamp string (safe
        because all timestamps in this store are produced by the same
        SimClock in the same consistent ISO format, so lexical comparison
        equals chronological comparison).
        """
        results = self._observations
        if bin_id is not None:
            results = [o for o in results if o.bin_id == bin_id]
        if since is not None:
            results = [o for o in results if o.timestamp >= since]
        return list(results)
