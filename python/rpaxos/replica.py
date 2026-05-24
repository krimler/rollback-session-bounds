"""Server-side replica with rejection gate."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .epoch import EpochLabel, Incarnation
from .client import OpResult, Response


class StaleEpochError(Exception):
    def __init__(self, client_incarnation: Incarnation, current_incarnation: Incarnation):
        self.client_incarnation = client_incarnation
        self.current_incarnation = current_incarnation
        super().__init__(
            f"StaleEpoch: client={client_incarnation}, current={current_incarnation}"
        )


@dataclass
class Checkpoint:
    checkpoint_id: int
    state: Dict[str, Any]
    created_at_epoch: EpochLabel
    log_position: int


@dataclass
class ReplicaStats:
    total_requests: int = 0
    accepted: int = 0
    rejected_stale: int = 0
    rollbacks_performed: int = 0


@dataclass
class Replica:
    replica_id: int
    n_replicas: int
    k_checkpoints: int

    state: Dict[str, Any] = field(default_factory=dict)
    epoch: EpochLabel = field(default_factory=EpochLabel.initial)
    decision_log: List[dict] = field(default_factory=list)
    checkpoints: Dict[int, Checkpoint] = field(default_factory=dict)
    stats: ReplicaStats = field(default_factory=ReplicaStats)

    def current_incarnation(self) -> Incarnation:
        return self.epoch.incarnation

    def gate(self, client_incarnation: Incarnation) -> bool:
        """Returns True if client is on current branch."""
        self.stats.total_requests += 1
        if client_incarnation != self.current_incarnation():
            self.stats.rejected_stale += 1
            return False
        self.stats.accepted += 1
        return True

    def handle_read(self, key: str, client_incarnation: Incarnation) -> Response:
        if not self.gate(client_incarnation):
            return Response(
                result=OpResult.STALE_EPOCH,
                incarnation=self.current_incarnation(),
            )
        return Response(
            result=OpResult.SUCCESS,
            value=self.state.get(key),
            incarnation=self.current_incarnation(),
            metadata_bits=Incarnation.encoding_bits(
                self.k_checkpoints, max(1, self.epoch.rc)
            ),
        )

    def handle_write(self, key: str, value: Any, client_incarnation: Incarnation) -> Response:
        if not self.gate(client_incarnation):
            return Response(
                result=OpResult.STALE_EPOCH,
                incarnation=self.current_incarnation(),
            )
        self.state[key] = value
        self.decision_log.append({
            "type": "write", "key": key, "value": value,
            "incarnation": self.current_incarnation(),
            "log_pos": len(self.decision_log),
        })
        return Response(
            result=OpResult.SUCCESS,
            value="ack",
            incarnation=self.current_incarnation(),
            metadata_bits=Incarnation.encoding_bits(
                self.k_checkpoints, max(1, self.epoch.rc)
            ),
        )

    def create_checkpoint(self, checkpoint_id: int) -> Checkpoint:
        cp = Checkpoint(
            checkpoint_id=checkpoint_id,
            state=dict(self.state),
            created_at_epoch=self.epoch,
            log_position=len(self.decision_log),
        )
        self.checkpoints[checkpoint_id] = cp
        while len(self.checkpoints) > self.k_checkpoints:
            oldest_id = min(self.checkpoints.keys())
            del self.checkpoints[oldest_id]
        return cp

    def execute_rollback(self, target_id: int) -> Incarnation:
        if target_id not in self.checkpoints:
            raise ValueError(f"Checkpoint {target_id} not found")

        cp = self.checkpoints[target_id]
        self.state = dict(cp.state)
        self.epoch = self.epoch.after_rollback(target_id)
        self.decision_log.append({
            "type": "rollback", "target": target_id,
            "incarnation": self.current_incarnation(),
            "log_pos": len(self.decision_log),
        })
        self.stats.rollbacks_performed += 1
        return self.current_incarnation()
