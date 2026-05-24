"""Tests for replica-side rejection gate and rollback execution."""

import pytest
from rpaxos.epoch import Incarnation, EpochLabel
from rpaxos.replica import Replica, Checkpoint, StaleEpochError
from rpaxos.client import OpResult


class TestReplicaGate:
    def setup_method(self):
        self.replica = Replica(replica_id=0, n_replicas=3, k_checkpoints=4)

    def test_gate_accepts_matching_incarnation(self):
        assert self.replica.gate(Incarnation.initial()) is True
        assert self.replica.stats.accepted == 1

    def test_gate_rejects_mismatched_incarnation(self):
        stale = Incarnation(rc=1, tid=2)
        assert self.replica.gate(stale) is False
        assert self.replica.stats.rejected_stale == 1

    def test_read_success(self):
        self.replica.state["x"] = 42
        resp = self.replica.handle_read("x", Incarnation.initial())
        assert resp.result == OpResult.SUCCESS
        assert resp.value == 42

    def test_read_stale_epoch(self):
        self.replica.state["x"] = 42
        stale = Incarnation(rc=1, tid=1)
        resp = self.replica.handle_read("x", stale)
        assert resp.result == OpResult.STALE_EPOCH
        assert resp.incarnation == Incarnation.initial()

    def test_write_success(self):
        resp = self.replica.handle_write("x", 99, Incarnation.initial())
        assert resp.result == OpResult.SUCCESS
        assert self.replica.state["x"] == 99
        assert len(self.replica.decision_log) == 1

    def test_write_stale_epoch(self):
        stale = Incarnation(rc=1, tid=1)
        resp = self.replica.handle_write("x", 99, stale)
        assert resp.result == OpResult.STALE_EPOCH
        assert "x" not in self.replica.state
        assert len(self.replica.decision_log) == 0


class TestReplicaRollback:
    def setup_method(self):
        self.replica = Replica(replica_id=0, n_replicas=3, k_checkpoints=4)
        self.replica.state = {"x": 10, "y": 20}
        self.replica.create_checkpoint(1)
        self.replica.state["x"] = 50
        self.replica.state["z"] = 30

    def test_rollback_restores_state(self):
        self.replica.execute_rollback(1)
        assert self.replica.state == {"x": 10, "y": 20}

    def test_rollback_advances_incarnation(self):
        new_inc = self.replica.execute_rollback(1)
        assert new_inc.rc == 1
        assert new_inc.tid == 1

    def test_rollback_appends_to_decision_log(self):
        self.replica.execute_rollback(1)
        assert self.replica.decision_log[-1]["type"] == "rollback"
        assert self.replica.decision_log[-1]["target"] == 1

    def test_multiple_rollbacks_to_same_target(self):
        """Paper's key insight: same target, different incarnations."""
        inc1 = self.replica.execute_rollback(1)
        self.replica.state["x"] = 100  # new work after rollback
        inc2 = self.replica.execute_rollback(1)
        assert inc1 != inc2
        assert inc1.tid == inc2.tid == 1
        assert inc1.rc == 1
        assert inc2.rc == 2

    def test_rollback_invalid_checkpoint(self):
        with pytest.raises(ValueError):
            self.replica.execute_rollback(999)

    def test_checkpoint_eviction(self):
        """Only k checkpoints are retained."""
        r = Replica(replica_id=0, n_replicas=3, k_checkpoints=3)
        r.state = {"a": 1}
        r.create_checkpoint(1)
        r.state = {"a": 2}
        r.create_checkpoint(2)
        r.state = {"a": 3}
        r.create_checkpoint(3)
        r.state = {"a": 4}
        r.create_checkpoint(4)  # should evict checkpoint 1
        assert 1 not in r.checkpoints
        assert 4 in r.checkpoints

    def test_gate_rejects_after_rollback(self):
        """After rollback, old incarnation is rejected."""
        old_inc = self.replica.current_incarnation()
        self.replica.execute_rollback(1)
        assert self.replica.gate(old_inc) is False

    def test_gate_accepts_new_incarnation_after_rollback(self):
        new_inc = self.replica.execute_rollback(1)
        assert self.replica.gate(new_inc) is True


class TestReplicaStats:
    def test_stats_tracking(self):
        r = Replica(replica_id=0, n_replicas=3, k_checkpoints=4)
        r.state = {"x": 1}
        r.create_checkpoint(1)

        r.handle_read("x", Incarnation.initial())
        r.handle_write("y", 2, Incarnation.initial())
        r.execute_rollback(1)
        r.handle_read("x", Incarnation.initial())  # stale now

        assert r.stats.accepted == 2
        assert r.stats.rejected_stale == 1
        assert r.stats.rollbacks_performed == 1
        assert r.stats.total_requests == 3
