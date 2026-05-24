"""Client-side epoch caching and retry logic."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Optional

from .epoch import Incarnation


class OpResult(Enum):
    SUCCESS = auto()
    STALE_EPOCH = auto()
    TIMEOUT = auto()


@dataclass
class Response:
    result: OpResult
    value: Any = None
    incarnation: Optional[Incarnation] = None
    metadata_bits: int = 0


@dataclass
class SessionStats:
    total_ops: int = 0
    successful_ops: int = 0
    stale_epoch_rejections: int = 0
    retries: int = 0
    rollbacks_witnessed: int = 0
    incarnations_seen: list = field(default_factory=list)

    @property
    def rejection_rate(self) -> float:
        if self.total_ops == 0:
            return 0.0
        return self.stale_epoch_rejections / self.total_ops

    @property
    def effective_throughput(self) -> float:
        if self.total_ops == 0:
            return 0.0
        return self.successful_ops / self.total_ops


@dataclass
class SessionState:
    session_id: str
    cached_incarnation: Incarnation = field(default_factory=Incarnation.initial)
    stats: SessionStats = field(default_factory=SessionStats)
    _anchor_incarnation: Optional[Incarnation] = field(default=None, repr=False)

    def update_incarnation(self, new_incarnation: Incarnation) -> bool:
        """Returns True if incarnation changed (rollback detected)."""
        if new_incarnation != self.cached_incarnation:
            self.cached_incarnation = new_incarnation
            self.stats.rollbacks_witnessed += 1
            self.stats.incarnations_seen.append(new_incarnation)
            return True
        return False


class Client:
    """R-Paxos client. Caches incarnation, retries on STALE_EPOCH."""

    def __init__(self, client_id: str, max_retries: int = 3):
        self.client_id = client_id
        self.max_retries = max_retries
        self.session = SessionState(session_id=client_id)

    @property
    def incarnation(self) -> Incarnation:
        return self.session.cached_incarnation

    def prepare_request(self) -> dict:
        return {
            "client_id": self.client_id,
            "incarnation": self.session.cached_incarnation,
        }

    def handle_response(self, response: Response) -> OpResult:
        self.session.stats.total_ops += 1

        if response.result == OpResult.SUCCESS:
            self.session.stats.successful_ops += 1
            if response.incarnation is not None:
                self.session.update_incarnation(response.incarnation)
            return OpResult.SUCCESS

        elif response.result == OpResult.STALE_EPOCH:
            self.session.stats.stale_epoch_rejections += 1
            if response.incarnation is not None:
                self.session.update_incarnation(response.incarnation)
            return OpResult.STALE_EPOCH

        return response.result

    def execute_with_retry(self, operation_fn) -> Response:
        """Run operation, retry on STALE_EPOCH."""
        for attempt in range(self.max_retries + 1):
            response = operation_fn(self.session.cached_incarnation)
            result = self.handle_response(response)

            if result == OpResult.SUCCESS:
                return response
            elif result == OpResult.STALE_EPOCH:
                if attempt < self.max_retries:
                    self.session.stats.retries += 1
                continue
            else:
                return response

        return response
