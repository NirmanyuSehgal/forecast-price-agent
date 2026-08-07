from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from ..config_loader import ConnectorConfig, DomainConfig, SourceSpec
from .base import BaseConnector, CanonicalFrame


class SyntheticConnector(BaseConnector):
    """Seeded generator producing a reproducible canonical dataset.

    Signal = trend + weekly/yearly seasonality + promotion spikes + noise,
    with covariates: price, promo, temperature, competitor_price.
    Requires no external credentials; used for dev, CI, and demos.
    """

    def __init__(
        self,
        spec: SourceSpec,
        domain: DomainConfig,
        seed: int = 42,
    ) -> None:
        self.spec = spec
        self.domain = domain
        self.seed = seed

    @classmethod
    def from_config(
        cls,
        cfg: ConnectorConfig,
        domain: DomainConfig,
        source_name: str | None = None,
        store: dict | None = None,
    ) -> "SyntheticConnector":
        name = source_name or cfg.default_source
        if name not in cfg.sources:
            raise KeyError(f"Source '{name}' not found in connector config")
        spec = cfg.sources[name]
        if not spec.enabled:
            raise ValueError(f"Source '{name}' is disabled")
        return cls(spec, domain, seed=spec.seed)

    def fetch(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> CanonicalFrame:
        start = start or pd.Timestamp(self.spec.start_date)
        start = pd.Timestamp(start)
        end = pd.Timestamp(end) if end else start + timedelta(days=self.spec.days - 1)
        dates = pd.date_range(start, end, freq=self.spec.freq)
        n = len(dates)
        rng = np.random.default_rng(self.seed)

        rows: list[dict] = []
        for e in range(self.spec.n_entities):
            base_q = 200 + rng.uniform(-50, 50)
            elasticity = rng.uniform(1.0, 2.0)  # own-price elasticity (negative demand/price)
            base_price = rng.uniform(9.0, 11.0)
            trend = np.linspace(0, rng.uniform(20, 80), n)
            weekly = 15 * np.sin(2 * np.pi * np.arange(n) / 7.0)
            yearly = 40 * np.sin(2 * np.pi * np.arange(n) / 365.25)

            # time-varying price: smooth random walk around base_price
            shocks = rng.normal(0, 0.15, n).cumsum()
            shocks = shocks - shocks.mean()
            price = base_price + 0.6 * shocks
            price = np.clip(price, base_price * 0.7, base_price * 1.3)

            promo = rng.integers(0, 2, n).astype(float)
            promo_discount = promo * rng.uniform(0.1, 0.25, n) * base_price  # promo lowers price
            price_daily = np.maximum(price - promo_discount, base_price * 0.6)

            promo_uplift = promo * rng.uniform(20, 50, n)
            temperature = 15 + 10 * np.sin(2 * np.pi * np.arange(n) / 365.25) + rng.normal(0, 2, n)
            competitor_price = price_daily * rng.uniform(0.95, 1.05)
            noise = rng.normal(0, 6, n)

            log_q = (
                np.log(base_q)
                + trend / base_q
                + (weekly + yearly + promo_uplift + noise) / base_q
                - elasticity * np.log(price_daily / base_price)
            )
            demand = np.exp(log_q)
            demand = np.maximum(demand, 1.0)

            for i, d in enumerate(dates):
                rows.append(
                    {
                        "entity_id": f"E{e:03d}",
                        "timestamp": d,
                        "target": float(demand[i]),
                        "price": float(price_daily[i]),
                        "promo": float(promo[i]),
                        "temperature": float(temperature[i]),
                        "competitor_price": float(competitor_price[i]),
                    }
                )

        df = pd.DataFrame(rows)
        return CanonicalFrame(domain=self.domain.domain, frequency=self.spec.freq, data=df)

    def health(self) -> dict[str, Any]:
        return {"status": "ok", "detail": f"Synthetic connector ready (seed={self.seed})"}
