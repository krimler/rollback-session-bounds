"""Event-driven R-Paxos cluster simulator.

Simulates a full cluster with concurrent clients, message-passing delays,
and adversarial rollback injection. Tracks latencies, rejection counts,
and recovery times.
"""

import heapq
import random
from dataclasses import dataclass, field
from typing import List, Optional

from rpaxos.epoch import Incarnation
from rpaxos.client import Client, OpResult, Response
from rpaxos.replica import Replica
from .network import LatencyModel


@dataclass(order=True)
class Event:
    """A scheduled event in the simulation."""
    time_ms: float
    event_type: str = field(compare=False)
    data: dict = field(compare=False, default_factory=dict)


@dataclass
class OpRecord:
    """Record of a completed operation for analysis."""
    client_id: str
    start_time_ms: float
    end_time_ms: float
    latency_ms: float
    was_rejected: bool
    retries: int
    incarnation_at_start: Incarnation
    incarnation_at_end: Incarnation


class SimulatedCluster:
    """Event-driven simulation of an R-Paxos cluster."""

    def __init__(
        self,
        n_replicas: int = 5,
        k_checkpoints: int = 16,
        n_clients: int = 50,
        latency: LatencyModel = None,
        seed: int = 42,
    ):
        self.n_replicas = n_replicas
        self.k_checkpoints = k_checkpoints
        self.latency = latency or LatencyModel.lan()
        self.rng = random.Random(seed)

        # Create replicas
        self.replicas = [
            Replica(i, n_replicas, k_checkpoints) for i in range(n_replicas)
        ]
        for i in range(1, k_checkpoints + 1):
            for r in self.replicas:
                r.state[f"key_{i}"] = f"val_{i}"
                r.create_checkpoint(i)

        # Create clients
        self.clients = [Client(client_id=f"c{i}") for i in range(n_clients)]

        # Simulation state
        self.clock_ms = 0.0
        self.event_queue: List[Event] = []
        self.op_records: List[OpRecord] = []
        self.rollback_times: List[float] = []

    @property
    def current_incarnation(self) -> Incarnation:
        return self.replicas[0].current_incarnation()

    def rollback(self, target_id: int):
        """Execute an atomic rollback across all replicas."""
        for r in self.replicas:
            r.execute_rollback(target_id)
        self.rollback_times.append(self.clock_ms)

    def run_workload(
        self,
        total_ops: int,
        rollback_rate: float = 0.01,
        ops_per_ms: float = 10.0,
    ) -> dict:
        """Run a workload with periodic rollbacks.

        Args:
            total_ops: Total operations to simulate
            rollback_rate: Fraction of ops where a rollback fires
            ops_per_ms: Client request rate (operations per millisecond)
        """
        # Schedule rollbacks
        n_rollbacks = max(1, int(total_ops * rollback_rate))
        rollback_positions = sorted(
            self.rng.sample(range(1, total_ops), min(n_rollbacks, total_ops - 1))
        )
        rollback_set = set(rollback_positions)

        inter_op_ms = 1.0 / ops_per_ms

        for op_idx in range(total_ops):
            self.clock_ms += inter_op_ms

            # Check for rollback
            if op_idx in rollback_set:
                target = self.rng.randint(1, self.k_checkpoints)
                self.rollback(target)

            # Pick a client and execute
            client = self.clients[op_idx % len(self.clients)]
            record = self._execute_op(client)
            self.op_records.append(record)

        return self._summarize()

    def _execute_op(self, client: Client) -> OpRecord:
        """Execute one operation with potential retry."""
        start = self.clock_ms
        start_inc = client.incarnation
        retries = 0

        # Send request, get response (takes 1 RTT)
        rtt = self.latency.rtt(self.rng)
        leader = self.replicas[0]
        resp = leader.handle_read("key_1", client.incarnation)
        result = client.handle_response(resp)

        if result == OpResult.STALE_EPOCH:
            retries = 1
            # Retry with refreshed incarnation (another RTT)
            rtt += self.latency.rtt(self.rng)
            resp = leader.handle_read("key_1", client.incarnation)
            client.handle_response(resp)

        end = start + rtt
        return OpRecord(
            client_id=client.client_id,
            start_time_ms=start,
            end_time_ms=end,
            latency_ms=rtt,
            was_rejected=(retries > 0),
            retries=retries,
            incarnation_at_start=start_inc,
            incarnation_at_end=client.incarnation,
        )

    def _summarize(self) -> dict:
        """Produce summary statistics from the simulation."""
        latencies = [r.latency_ms for r in self.op_records]
        rejected = [r for r in self.op_records if r.was_rejected]

        import numpy as np
        return {
            'total_ops': len(self.op_records),
            'total_rollbacks': len(self.rollback_times),
            'rejection_count': len(rejected),
            'rejection_rate': len(rejected) / len(self.op_records),
            'rejections_per_rollback': len(rejected) / max(1, len(self.rollback_times)),
            'latency_p50_ms': float(np.percentile(latencies, 50)),
            'latency_p99_ms': float(np.percentile(latencies, 99)),
            'latency_p999_ms': float(np.percentile(latencies, 99.9)),
            'latency_max_ms': max(latencies),
            'total_time_ms': self.clock_ms,
        }
