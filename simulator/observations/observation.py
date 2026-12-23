"""Observation model: what a sensor or a worker REPORTED, never hidden truth."""

from dataclasses import dataclass


@dataclass
class Observation:
    observation_id: str
    timestamp: str  # ISO datetime string (simulation time, not wall-clock)
    bin_id: str
    sensor_reading_pct: float
    source: str = "SENSOR"
    sequence: int = 0
