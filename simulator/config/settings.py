"""
Simulator service settings.

Phase 1 scope: host/port, tick length, simulated start datetime, and the
path to the static area config. No feature flags for later engines
(traffic, weather, festival, etc.) are added yet -- they'll be introduced
alongside the phases that implement them.

Phase 2 addition (additive only -- nothing above this docstring's Phase 1
description was changed): a second config path + loader for the sibling
bins/trucks seed file, mirroring load_area_config()'s existing pattern
exactly.
"""

import os
from datetime import datetime
from pathlib import Path

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent  # .../simulator


class Settings:
    def __init__(self) -> None:
        self.host: str = os.getenv("SIM_HOST", "0.0.0.0")
        self.port: int = int(os.getenv("SIM_PORT", "8000"))

        self.tick_length_minutes: int = int(os.getenv("SIM_TICK_MINUTES", "5"))

        # Default: a Monday morning in monsoon season (August), matching the
        # "Normal Monday" baseline scenario planned for a later phase.
        self.sim_start_datetime: datetime = datetime.fromisoformat(
            os.getenv("SIM_START_DATETIME", "2026-08-17T08:00:00")
        )

        self.area_config_path: Path = BASE_DIR / "config" / "area_config.yaml"

        # Phase 2: sibling config, never merged into area_config.yaml.
        self.bins_trucks_config_path: Path = (
            BASE_DIR / "config" / "bins_trucks_config.yaml"
        )

    def load_area_config(self) -> dict:
        with open(self.area_config_path, "r") as f:
            return yaml.safe_load(f)

    def load_bins_trucks_config(self) -> dict:
        """Phase 2. Loads bins, trucks, AND the ground_truth section (as
        raw dict data) from the sibling config file. What each caller does
        with the returned dict is where isolation is actually enforced --
        this method itself is a dumb, symmetric YAML loader, exactly like
        load_area_config()."""
        with open(self.bins_trucks_config_path, "r") as f:
            return yaml.safe_load(f)


settings = Settings()
