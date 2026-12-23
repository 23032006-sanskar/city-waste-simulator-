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

        # --- Contract / v1 upgrade settings (additive) ---
        self.simulator_version: str = "1.0.0-upgrade"
        self.contract_version: str = "1.0"
        # Offset added to simulation timestamps in v1 responses (ISO-8601 timezone).
        self.timezone_offset: str = os.getenv("SIM_TIMEZONE_OFFSET", "+05:30")
        # "local" = developer mode (HTTP to loopback allowed). "shared" = stricter remote rules.
        self.deployment_mode: str = os.getenv("SIM_DEPLOYMENT_MODE", "local").strip().lower()
        self.allowed_decision_hosts: tuple = tuple(
            host.strip().lower()
            for host in os.getenv("SIM_ALLOWED_DECISION_HOSTS", "").split(",")
            if host.strip()
        )
        self.relay_timeout_seconds: float = float(os.getenv("SIM_RELAY_TIMEOUT_SECONDS", "10"))
        self.relay_max_response_bytes: int = int(os.getenv("SIM_RELAY_MAX_RESPONSE_BYTES", "1000000"))
        self.relay_rate_limit_per_minute: int = int(os.getenv("SIM_RELAY_RATE_LIMIT_PER_MINUTE", "120"))
        self.run_rate_limit_per_minute: int = int(os.getenv("SIM_RUN_RATE_LIMIT_PER_MINUTE", "30"))
        self.api_token: str = os.getenv("SIM_API_TOKEN", "").strip()
        self.city_profiles_dir: Path = Path(
            os.getenv("SIM_CITY_PROFILES_DIR", str(BASE_DIR / "city_profiles"))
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
