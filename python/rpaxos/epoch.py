"""Incarnation and epoch label types."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True, slots=True)
class Incarnation:
    """Branch identifier (rc, tid). Unique per rollback event."""

    rc: int
    tid: Optional[int]

    def __post_init__(self):
        if self.rc < 0:
            raise ValueError(f"rc must be non-negative, got {self.rc}")
        if self.rc == 0 and self.tid is not None:
            raise ValueError("Initial epoch (rc=0) must have tid=None")
        if self.rc > 0 and self.tid is None:
            raise ValueError("Post-rollback incarnation must have a tid")

    @staticmethod
    def initial() -> Incarnation:
        return Incarnation(rc=0, tid=None)

    def after_rollback(self, target_id: int) -> Incarnation:
        return Incarnation(rc=self.rc + 1, tid=target_id)

    @staticmethod
    def encoding_bits(k: int, max_R: int) -> int:
        """ceil(log2 k) + ceil(log2 R) bits."""
        if k < 1 or max_R < 1:
            raise ValueError(f"k and R must be >= 1, got k={k}, R={max_R}")
        bits_tid = math.ceil(math.log2(k)) if k > 1 else 0
        bits_rc = math.ceil(math.log2(max_R)) if max_R > 1 else 0
        return bits_tid + bits_rc

    @staticmethod
    def lower_bound_bits(k: int, max_R: int) -> int:
        """ceil(log2(kR)) bits."""
        universe_size = k * max_R
        if universe_size <= 1:
            return 0
        return math.ceil(math.log2(universe_size))

    @staticmethod
    def encoding_gap(k: int, max_R: int) -> int:
        return Incarnation.encoding_bits(k, max_R) - Incarnation.lower_bound_bits(k, max_R)

    def encode(self, k: int, max_R: int) -> int:
        """Encode as integer. 0 = initial epoch."""
        if self.rc == 0:
            return 0
        return (self.rc - 1) * k + (self.tid - 1) + 1

    @staticmethod
    def decode(code: int, k: int) -> Incarnation:
        if code == 0:
            return Incarnation.initial()
        code -= 1
        rc = code // k + 1
        tid = code % k + 1
        return Incarnation(rc=rc, tid=tid)


@dataclass(frozen=True, slots=True)
class EpochLabel:
    """Full epoch label (ballot, rc, tid). Only (rc, tid) is client-visible."""

    ballot: int
    incarnation: Incarnation

    @staticmethod
    def initial() -> EpochLabel:
        return EpochLabel(ballot=0, incarnation=Incarnation.initial())

    @property
    def rc(self) -> int:
        return self.incarnation.rc

    @property
    def tid(self) -> Optional[int]:
        return self.incarnation.tid

    def after_rollback(self, target_id: int) -> EpochLabel:
        return EpochLabel(
            ballot=self.ballot,
            incarnation=self.incarnation.after_rollback(target_id),
        )

    def with_new_ballot(self, ballot: int) -> EpochLabel:
        return EpochLabel(ballot=ballot, incarnation=self.incarnation)

    def __lt__(self, other: EpochLabel) -> bool:
        return (self.ballot, self.rc) < (other.ballot, other.rc)

    def __le__(self, other: EpochLabel) -> bool:
        return (self.ballot, self.rc) <= (other.ballot, other.rc)
