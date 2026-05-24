"""Tests for version-vector EC protocol."""

import pytest
from rpaxos.epoch import Incarnation
from rpaxos.version_vector import VersionVector, VVClient


class TestVersionVector:
    def test_initial(self):
        vv = VersionVector.initial(5)
        assert len(vv) == 5
        assert all(e == Incarnation.initial() for e in vv.entries)

    def test_update(self):
        vv = VersionVector.initial(3)
        new_inc = Incarnation(rc=1, tid=2)
        vv2 = vv.update(1, new_inc)
        assert vv2.get(1) == new_inc
        assert vv2.get(0) == Incarnation.initial()

    def test_dominates(self):
        vv1 = VersionVector(entries=[
            Incarnation(rc=1, tid=1),
            Incarnation(rc=2, tid=1),
            Incarnation(rc=1, tid=2),
        ])
        vv2 = VersionVector(entries=[
            Incarnation(rc=1, tid=1),
            Incarnation(rc=1, tid=1),
            Incarnation(rc=1, tid=2),
        ])
        assert vv1.dominates(vv2)
        assert not vv2.dominates(vv1)

    def test_concurrent(self):
        vv1 = VersionVector(entries=[
            Incarnation(rc=2, tid=1),
            Incarnation(rc=1, tid=1),
        ])
        vv2 = VersionVector(entries=[
            Incarnation(rc=1, tid=1),
            Incarnation(rc=2, tid=1),
        ])
        assert vv1.concurrent_with(vv2)

    def test_merge(self):
        vv1 = VersionVector(entries=[
            Incarnation(rc=2, tid=1),
            Incarnation(rc=1, tid=1),
        ])
        vv2 = VersionVector(entries=[
            Incarnation(rc=1, tid=2),
            Incarnation(rc=3, tid=1),
        ])
        merged = vv1.merge(vv2)
        assert merged.get(0).rc == 2  # max
        assert merged.get(1).rc == 3  # max

    def test_metadata_bits(self):
        vv = VersionVector.initial(5)
        # k=8, R=10: per-entry = ceil(log2(8)) + ceil(log2(10)) = 3 + 4 = 7
        # total = 5 * 7 = 35
        bits = vv.metadata_bits(8, 10)
        assert bits == 35


class TestVVClient:
    def test_initial(self):
        c = VVClient(client_id="c1", n_replicas=3)
        assert len(c.vector) == 3

    def test_monotonic_read_check(self):
        c = VVClient(client_id="c1", n_replicas=3)
        # Update client vector
        c.vector = VersionVector(entries=[
            Incarnation(rc=1, tid=1),
            Incarnation(rc=1, tid=1),
            Incarnation(rc=1, tid=1),
        ])
        # Response that dominates: passes MR
        resp_good = VersionVector(entries=[
            Incarnation(rc=2, tid=1),
            Incarnation(rc=1, tid=1),
            Incarnation(rc=1, tid=1),
        ])
        assert c.check_monotonic_read(resp_good) is True

        # Response that doesn't dominate: fails MR
        resp_bad = VersionVector(entries=[
            Incarnation(rc=0, tid=None),
            Incarnation(rc=1, tid=1),
            Incarnation(rc=1, tid=1),
        ])
        assert c.check_monotonic_read(resp_bad) is False

    def test_metadata_bits_n_factor(self):
        """EC client metadata scales with n."""
        c3 = VVClient(client_id="c1", n_replicas=3)
        c10 = VVClient(client_id="c2", n_replicas=10)
        ratio = c10.metadata_bits(8, 10) / c3.metadata_bits(8, 10)
        assert ratio == pytest.approx(10.0 / 3.0)
