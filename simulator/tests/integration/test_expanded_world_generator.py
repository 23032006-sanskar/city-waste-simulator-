"""Regression test: rerunning the expanded-world generator must not grow the world."""

import shutil
from pathlib import Path

import yaml

import scripts.build_bhubaneswar_world as world_gen
import scripts.build_city_profiles as city_profiles

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_FILES = ("area_config.yaml", "bins_trucks_config.yaml")


def _config_snapshot(config_dir):
    return {name: (config_dir / name).read_bytes() for name in CONFIG_FILES}


def test_expanded_world_generator_is_idempotent(tmp_path, monkeypatch):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in CONFIG_FILES:
        shutil.copyfile(PROJECT_ROOT / "config" / name, config_dir / name)

    monkeypatch.setattr(world_gen, "ROOT", tmp_path)
    monkeypatch.setattr(city_profiles, "ROOT", tmp_path)

    before = _config_snapshot(config_dir)
    world_gen.main()
    after_first = _config_snapshot(config_dir)
    world_gen.main()
    after_second = _config_snapshot(config_dir)

    assert after_first == before
    assert after_second == after_first

    area = yaml.safe_load((config_dir / "area_config.yaml").read_text(encoding="utf-8"))
    bt = yaml.safe_load((config_dir / "bins_trucks_config.yaml").read_text(encoding="utf-8"))
    bins = bt["bins"]
    assert len(area["nodes"]) == 66
    assert len(area["roads"]) == 142
    assert len(bins) == 98
    assert len(bt["trucks"]) == 16
    assert sum(1 for b in bins if b["iot_available"]) == 35
    assert len(bt["ground_truth"]["bins"]) == 98
