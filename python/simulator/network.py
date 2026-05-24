"""Network latency models for the event-driven simulator.

Provides configurable latency distributions for simulating:
- LAN (intra-datacenter): ~0.1-1ms
- Cross-AZ (same region): ~1-5ms
- Cross-region (WAN): ~50-200ms
"""

import random
from dataclasses import dataclass


@dataclass
class LatencyModel:
    """Configurable network latency with jitter."""

    base_ms: float
    jitter_ms: float = 0.0
    name: str = "custom"

    def sample(self, rng: random.Random = None) -> float:
        """Sample a one-way latency in milliseconds."""
        if rng is None:
            rng = random.Random()
        if self.jitter_ms == 0:
            return self.base_ms
        return self.base_ms + rng.uniform(-self.jitter_ms, self.jitter_ms)

    def rtt(self, rng: random.Random = None) -> float:
        """Sample a round-trip time (2 * one-way latency)."""
        return self.sample(rng) + self.sample(rng)

    @staticmethod
    def lan():
        return LatencyModel(base_ms=0.5, jitter_ms=0.2, name="LAN")

    @staticmethod
    def cross_az():
        return LatencyModel(base_ms=2.0, jitter_ms=1.0, name="Cross-AZ")

    @staticmethod
    def cross_region():
        return LatencyModel(base_ms=100.0, jitter_ms=30.0, name="Cross-Region")
