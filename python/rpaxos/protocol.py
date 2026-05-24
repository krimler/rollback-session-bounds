"""R-Paxos cluster: ties replicas together with quorum logic."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, List, Optional

from .epoch import EpochLabel, Incarnation
from .replica import Replica
from .client import Client, OpResult, Response


@dataclass
class RollbackEvent:
    timestamp: float
    target_id: int
    old_incarnation: Incarnation
    new_incarnation: Incarnation


@dataclass
class RPaxosCluster:
    n_replicas: int
    k_checkpoints: int
    f_faults: int = 0

    replicas: List[Replica] = field(default_factory=list, init=False)
    rollback_history: List[RollbackEvent] = field(default_factory=list, init=False)
    _time: float = field(default=0.0, init=False)

    def __post_init__(self):
        if self.f_faults == 0:
            self.f_faults = (self.n_replicas - 1) // 2
        self.replicas = [
            Replica(replica_id=i, n_replicas=self.n_replicas, k_checkpoints=self.k_checkpoints)
            for i in range(self.n_replicas)
        ]

    @property
    def quorum_size(self) -> int:
        return self.f_faults + 1

    @property
    def current_incarnation(self) -> Incarnation:
        return self.replicas[0].current_incarnation()

    @property
    def rollback_count(self) -> int:
        return len(self.rollback_history)

    def write(self, key: str, value: Any, client: Client) -> Response:
        leader = self.replicas[0]
        response = leader.handle_write(key, value, client.incarnation)
        if response.result == OpResult.SUCCESS:
            for replica in self.replicas[1:self.quorum_size]:
                replica.state[key] = value
                replica.decision_log.append({
                    "type": "write", "key": key, "value": value,
                    "incarnation": replica.current_incarnation(),
                    "log_pos": len(replica.decision_log),
                })
        return response

    def read(self, key: str, client: Client) -> Response:
        return self.replicas[0].handle_read(key, client.incarnation)

    def create_checkpoint(self, checkpoint_id: int):
        for replica in self.replicas:
            replica.create_checkpoint(checkpoint_id)

    def rollback(self, target_id: int, timestamp: Optional[float] = None) -> Incarnation:
        if timestamp is None:
            self._time += 1.0
            timestamp = self._time

        old_incarnation = self.current_incarnation
        new_incarnation = None
        for replica in self.replicas:
            new_incarnation = replica.execute_rollback(target_id)

        self.rollback_history.append(RollbackEvent(
            timestamp=timestamp, target_id=target_id,
            old_incarnation=old_incarnation, new_incarnation=new_incarnation,
        ))
        return new_incarnation

    def metadata_bits_per_response(self) -> int:
        R = max(1, self.rollback_count)
        return Incarnation.encoding_bits(self.k_checkpoints, R)

    def lower_bound_bits(self) -> int:
        R = max(1, self.rollback_count)
        return Incarnation.lower_bound_bits(self.k_checkpoints, R)


@dataclass
class VersionVectorEC:
    """EC baseline with independent per-replica rollback."""

    n_replicas: int
    k_checkpoints: int

    replicas: List[Replica] = field(default_factory=list, init=False)
    _per_replica_rollbacks: List[int] = field(default_factory=list, init=False)

    def __post_init__(self):
        self.replicas = [
            Replica(replica_id=i, n_replicas=self.n_replicas, k_checkpoints=self.k_checkpoints)
            for i in range(self.n_replicas)
        ]
        self._per_replica_rollbacks = [0] * self.n_replicas

    def rollback_replica(self, replica_id: int, target_id: int) -> Incarnation:
        self._per_replica_rollbacks[replica_id] += 1
        return self.replicas[replica_id].execute_rollback(target_id)

    def metadata_bits_per_response(self) -> int:
        max_R = max(1, max(self._per_replica_rollbacks))
        per_replica = Incarnation.encoding_bits(self.k_checkpoints, max_R)
        return self.n_replicas * per_replica

    def lower_bound_bits(self) -> int:
        max_R = max(1, max(self._per_replica_rollbacks))
        return self.n_replicas * Incarnation.lower_bound_bits(self.k_checkpoints, max_R)
