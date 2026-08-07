from __future__ import annotations

from src.config_loader import (
    load_connector_config,
    load_domain_config,
    load_settings,
)

CONFIG_DIR = "config"


def test_load_connector_config():
    cfg = load_connector_config(f"{CONFIG_DIR}/connectors.yaml")
    assert cfg.default_source == "synthetic"
    assert "synthetic" in cfg.sources
    assert cfg.sources["synthetic"].enabled is True
    assert cfg.sources["synthetic"].n_entities == 12


def test_load_domain_config():
    dom = load_domain_config(f"{CONFIG_DIR}/domains/retail.yaml")
    assert dom.domain == "retail"
    assert dom.target == "demand"
    assert "price" in dom.covariates
    assert dom.constraints["margin_floor"] == 0.20


def test_load_settings():
    s = load_settings(f"{CONFIG_DIR}/settings.yaml")
    assert s.random_seed == 42
    assert s.checkpoint["backend"] == "sqlite"
