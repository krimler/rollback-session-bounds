"""Version-vector protocol for EC systems (Brzezinski et al. baseline).

Each response carries n incarnations, one per replica.
Cost: n * (ceil(log2 k) + ceil(log2 R)) bits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from .epoch import Incarnation


@dataclass
class VersionVector:
    entries: List[Incarnation]

    @staticmethod
    def initial(n: int) -> VersionVector:
        return VersionVector(entries=[Incarnation.initial()] * n)

    def __len__(self) -> int:
        return len(self.entries)

    def get(self, replica_id: int) -> Incarnation:
        return self.entries[replica_id]

    def update(self, replica_id: int, incarnation: Incarnation) -> VersionVector:
        new_entries = list(self.entries)
        new_entries[replica_id] = incarnation
        return VersionVector(entries=new_entries)

    def dominates(self, other: VersionVector) -> bool:
        return all(s.rc >= o.rc for s, o in zip(self.entries, other.entries))

    def concurrent_with(self, other: VersionVector) -> bool:
        return not self.dominates(other) and not other.dominates(self)

    def metadata_bits(self, k: int, max_R: int) -> int:
        return len(self.entries) * Incarnation.encoding_bits(k, max_R)

    def merge(self, other: VersionVector) -> VersionVector:
        merged = []
        for s, o in zip(self.entries, other.entries):
            merged.append(s if s.rc >= o.rc else o)
        return VersionVector(entries=merged)


@dataclass
class VVClient:
    """EC client with version vector."""

    client_id: str
    n_replicas: int
    vector: VersionVector = field(init=False)

    def __post_init__(self):
        self.vector = VersionVector.initial(self.n_replicas)

    def check_monotonic_read(self, response_vector: VersionVector) -> bool:
        return response_vector.dominates(self.vector)

    def check_read_your_writes(self, replica_id: int, response_incarnation: Incarnation) -> bool:
        return response_incarnation.rc >= self.vector.get(replica_id).rc

    def update_from_response(self, response_vector: VersionVector):
        self.vector = self.vector.merge(response_vector)

    def metadata_bits(self, k: int, max_R: int) -> int:
        return self.vector.metadata_bits(k, max_R)
