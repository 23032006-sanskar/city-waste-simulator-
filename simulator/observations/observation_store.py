"""ObservationStore -- append-only, in-memory, with monotonic sequence numbers."""

from typing import List, Optional

from observations.observation import Observation


class ObservationStore:
    def __init__(self) -> None:
        self._observations: List[Observation] = []
        self._next_sequence = 1

    def add(self, observation: Observation) -> Observation:
        observation.sequence = self._next_sequence
        self._next_sequence += 1
        self._observations.append(observation)
        return observation

    def list_all(self) -> List[Observation]:
        return list(self._observations)

    def list_since(self, sequence: int) -> List[Observation]:
        return [item for item in self._observations if item.sequence > sequence]

    @property
    def last_sequence(self) -> int:
        return self._next_sequence - 1

    def query(
        self,
        bin_id: Optional[str] = None,
        since: Optional[str] = None,
        source: Optional[str] = None,
    ) -> List[Observation]:
        results = self._observations
        if bin_id is not None:
            results = [o for o in results if o.bin_id == bin_id]
        if since is not None:
            results = [o for o in results if o.timestamp >= since]
        if source is not None:
            results = [o for o in results if o.source == source]
        return list(results)
