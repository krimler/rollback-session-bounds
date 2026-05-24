"""Randomized BIP via fingerprinting.

Uses a hash to detect branch changes with fewer bits, at the cost of
a small false-accept probability per operation.
"""

from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import dataclass

from .epoch import Incarnation


@dataclass(frozen=True)
class FingerprintConfig:
    fingerprint_bits: int
    session_seed: bytes

    @staticmethod
    def for_target_failure_rate(delta: float, session_length: int) -> FingerprintConfig:
        """Compute fingerprint size for target session failure rate."""
        epsilon = delta / session_length
        bits = math.ceil(math.log2(1.0 / epsilon))
        seed = hashlib.sha256(struct.pack("!d", delta)).digest()[:16]
        return FingerprintConfig(fingerprint_bits=bits, session_seed=seed)

    @staticmethod
    def crossover_point(k: int, max_R: int) -> float:
        """Session length where randomized matches deterministic."""
        return k * max_R

    @property
    def collision_probability(self) -> float:
        return 1.0 / (2**self.fingerprint_bits)

    def session_failure_probability(self, session_length: int) -> float:
        return 1.0 - (1.0 - self.collision_probability) ** session_length


def fingerprint_incarnation(incarnation: Incarnation, config: FingerprintConfig) -> int:
    data = struct.pack("!i i", incarnation.rc, incarnation.tid or 0)
    h = hashlib.sha256(config.session_seed + data).digest()
    full_int = int.from_bytes(h[:8], "big")
    mask = (1 << config.fingerprint_bits) - 1
    return full_int & mask


def check_bip_randomized(
    client_incarnation: Incarnation,
    server_incarnation: Incarnation,
    config: FingerprintConfig,
) -> bool:
    """Returns True if fingerprints match (same branch, or false positive)."""
    fp_client = fingerprint_incarnation(client_incarnation, config)
    fp_server = fingerprint_incarnation(server_incarnation, config)
    return fp_client == fp_server
