"""Tests for the full R-Paxos cluster and EC version-vector baseline."""

import pytest
from rpaxos.epoch import Incarnation
from rpaxos.client import Client, OpResult
from rpaxos.protocol import RPaxosCluster, VersionVectorEC


class TestRPaxosCluster:
    def setup_method(self):
        self.cluster = RPaxosCluster(n_replicas=3, k_checkpoints=4)
        self.client = Client(client_id="c1")

    def test_initial_state(self):
        assert self.cluster.current_incarnation == Incarnation.initial()
        assert self.cluster.rollback_count == 0

    def test_write_and_read(self):
        resp = self.cluster.write("x", 42, self.client)
        assert resp.result == OpResult.SUCCESS
        self.client.handle_response(resp)

        resp = self.cluster.read("x", self.client)
        assert resp.result == OpResult.SUCCESS
        assert resp.value == 42

    def test_rollback_causes_stale_epoch(self):
        self.cluster.create_checkpoint(1)
        self.cluster.write("x", 42, self.client)
        self.client.handle_response(
            self.cluster.read("x", self.client)
        )

        self.cluster.rollback(1)

        resp = self.cluster.read("x", self.client)
        assert resp.result == OpResult.STALE_EPOCH

    def test_client_recovers_after_stale_epoch(self):
        self.cluster.create_checkpoint(1)
        self.cluster.write("x", 42, self.client)
        self.client.handle_response(
            self.cluster.read("x", self.client)
        )

        self.cluster.rollback(1)

        # First op: STALEEPOCH
        resp = self.cluster.read("x", self.client)
        assert resp.result == OpResult.STALE_EPOCH
        self.client.handle_response(resp)

        # Second op: success (client refreshed)
        resp = self.cluster.read("x", self.client)
        assert resp.result == OpResult.SUCCESS

    def test_multiple_rollbacks(self):
        self.cluster.create_checkpoint(1)
        self.cluster.create_checkpoint(2)

        self.cluster.rollback(1)
        assert self.cluster.current_incarnation == Incarnation(rc=1, tid=1)

        self.cluster.rollback(2)
        assert self.cluster.current_incarnation == Incarnation(rc=2, tid=2)

        self.cluster.rollback(1)
        assert self.cluster.current_incarnation == Incarnation(rc=3, tid=1)

    def test_metadata_bits(self):
        self.cluster.create_checkpoint(1)
        self.cluster.rollback(1)
        bits = self.cluster.metadata_bits_per_response()
        # k=4, R=1: ceil(log2(4)) + ceil(log2(1)) = 2 + 0 = 2
        assert bits == 2

    def test_execute_with_retry_through_rollback(self):
        self.cluster.create_checkpoint(1)
        self.cluster.write("x", 10, self.client)
        self.client.handle_response(
            self.cluster.read("x", self.client)
        )

        self.cluster.rollback(1)

        def do_read(inc):
            return self.cluster.replicas[0].handle_read("x", inc)

        resp = self.client.execute_with_retry(do_read)
        assert resp.result == OpResult.SUCCESS
        assert self.client.session.stats.retries == 1

    def test_session_guarantees_within_incarnation(self):
        """Within an incarnation, linearizability gives all four guarantees."""
        self.cluster.write("x", 1, self.client)
        self.client.handle_response(self.cluster.read("x", self.client))

        self.cluster.write("x", 2, self.client)
        self.client.handle_response(self.cluster.read("x", self.client))

        resp = self.cluster.read("x", self.client)
        assert resp.value == 2  # MR: reads don't regress


class TestVersionVectorEC:
    def setup_method(self):
        self.ec = VersionVectorEC(n_replicas=5, k_checkpoints=8)

    def test_initial_state(self):
        assert all(
            r.current_incarnation() == Incarnation.initial()
            for r in self.ec.replicas
        )

    def test_independent_rollback(self):
        self.ec.replicas[0].state = {"x": 10}
        self.ec.replicas[0].create_checkpoint(1)

        inc = self.ec.rollback_replica(0, 1)
        assert inc.rc == 1
        assert inc.tid == 1
        # Other replicas unaffected
        assert self.ec.replicas[1].current_incarnation() == Incarnation.initial()

    def test_metadata_bits_scales_with_n(self):
        """EC metadata is n times larger than SMR."""
        for i, r in enumerate(self.ec.replicas):
            r.state = {"x": i}
            r.create_checkpoint(1)
            self.ec.rollback_replica(i, 1)

        ec_bits = self.ec.metadata_bits_per_response()
        # Single-replica bits
        single_bits = Incarnation.encoding_bits(8, 1)
        assert ec_bits == 5 * single_bits

    def test_separation_factor(self):
        """The separation is exactly factor n."""
        for i, r in enumerate(self.ec.replicas):
            r.state = {"x": i}
            r.create_checkpoint(1)
            self.ec.rollback_replica(i, 1)

        ec_bits = self.ec.metadata_bits_per_response()
        smr_cluster = RPaxosCluster(n_replicas=5, k_checkpoints=8)
        smr_cluster.create_checkpoint(1)
        smr_cluster.rollback(1)
        smr_bits = smr_cluster.metadata_bits_per_response()

        assert ec_bits == 5 * smr_bits
