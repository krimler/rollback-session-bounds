"""Tests for incarnation and epoch label types."""

import math
import pytest
from rpaxos.epoch import Incarnation, EpochLabel


class TestIncarnation:
    def test_initial(self):
        inc = Incarnation.initial()
        assert inc.rc == 0
        assert inc.tid is None

    def test_after_rollback(self):
        inc = Incarnation.initial()
        inc2 = inc.after_rollback(3)
        assert inc2.rc == 1
        assert inc2.tid == 3

    def test_chained_rollbacks(self):
        inc = Incarnation.initial()
        inc = inc.after_rollback(1)
        inc = inc.after_rollback(2)
        inc = inc.after_rollback(1)  # same target, different incarnation
        assert inc.rc == 3
        assert inc.tid == 1

    def test_same_target_different_incarnation(self):
        """Two rollbacks to same target produce distinct incarnations."""
        inc = Incarnation.initial()
        a = inc.after_rollback(5)
        b = a.after_rollback(5)
        assert a != b
        assert a.tid == b.tid == 5
        assert a.rc == 1
        assert b.rc == 2

    def test_frozen(self):
        inc = Incarnation(rc=1, tid=2)
        with pytest.raises(AttributeError):
            inc.rc = 5

    def test_validation_initial_with_tid(self):
        with pytest.raises(ValueError):
            Incarnation(rc=0, tid=3)

    def test_validation_post_rollback_no_tid(self):
        with pytest.raises(ValueError):
            Incarnation(rc=1, tid=None)

    def test_validation_negative_rc(self):
        with pytest.raises(ValueError):
            Incarnation(rc=-1, tid=None)

    def test_encoding_bits(self):
        # k=16, R=100: ceil(log2(16)) + ceil(log2(100)) = 4 + 7 = 11
        assert Incarnation.encoding_bits(16, 100) == 4 + 7

    def test_lower_bound_bits(self):
        # k=16, R=100: ceil(log2(1600)) = 11
        assert Incarnation.lower_bound_bits(16, 100) == math.ceil(math.log2(1600))

    def test_encoding_gap_at_most_one(self):
        """The paper proves the gap is at most 1 bit."""
        for k in [2, 4, 8, 16, 32, 64, 128, 256]:
            for R in [1, 2, 5, 10, 50, 100, 500, 1000]:
                gap = Incarnation.encoding_gap(k, R)
                assert gap in (0, 1), f"Gap={gap} for k={k}, R={R}"

    def test_encode_decode_roundtrip(self):
        k = 8
        for rc in range(1, 20):
            for tid in range(1, k + 1):
                inc = Incarnation(rc=rc, tid=tid)
                code = inc.encode(k, 20)
                decoded = Incarnation.decode(code, k)
                assert decoded == inc, f"Failed for {inc}"

    def test_encoding_bits_k1(self):
        # Edge case: k=1 means only one checkpoint target
        assert Incarnation.encoding_bits(1, 10) == math.ceil(math.log2(10))

    def test_encoding_bits_R1(self):
        # Edge case: R=1 means at most one rollback
        assert Incarnation.encoding_bits(16, 1) == math.ceil(math.log2(16))


class TestEpochLabel:
    def test_initial(self):
        e = EpochLabel.initial()
        assert e.ballot == 0
        assert e.rc == 0
        assert e.tid is None

    def test_after_rollback(self):
        e = EpochLabel.initial()
        e2 = e.after_rollback(3)
        assert e2.ballot == 0
        assert e2.rc == 1
        assert e2.tid == 3

    def test_ordering(self):
        e1 = EpochLabel(ballot=1, incarnation=Incarnation(rc=1, tid=1))
        e2 = EpochLabel(ballot=1, incarnation=Incarnation(rc=2, tid=1))
        e3 = EpochLabel(ballot=2, incarnation=Incarnation(rc=1, tid=1))
        assert e1 < e2  # same ballot, higher rc
        assert e1 < e3  # higher ballot
        assert e2 < e3  # ballot dominates

    def test_with_new_ballot(self):
        e = EpochLabel(ballot=1, incarnation=Incarnation(rc=3, tid=2))
        e2 = e.with_new_ballot(5)
        assert e2.ballot == 5
        assert e2.incarnation == e.incarnation
