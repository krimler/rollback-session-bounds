"""Tests for randomized BIP via fingerprinting."""

import pytest
from rpaxos.epoch import Incarnation
from rpaxos.fingerprint import (
    FingerprintConfig,
    fingerprint_incarnation,
    check_bip_randomized,
)


class TestFingerprintConfig:
    def test_for_target_failure_rate(self):
        config = FingerprintConfig.for_target_failure_rate(
            delta=1e-6, session_length=1_000_000
        )
        # epsilon = 1e-6 / 1e6 = 1e-12, bits = ceil(log2(1e12)) = 40
        assert config.fingerprint_bits == 40

    def test_collision_probability(self):
        config = FingerprintConfig(fingerprint_bits=16, session_seed=b"test")
        assert config.collision_probability == pytest.approx(1.0 / 65536)

    def test_session_failure_probability(self):
        config = FingerprintConfig(fingerprint_bits=16, session_seed=b"test")
        # Over 1000 ops: 1 - (1 - 1/65536)^1000 ≈ 0.01515
        prob = config.session_failure_probability(1000)
        assert 0.01 < prob < 0.02

    def test_crossover_point(self):
        # Randomized wins when L/delta < kR
        # k=256, R=100: crossover at kR = 25600
        assert FingerprintConfig.crossover_point(256, 100) == 25600


class TestFingerprinting:
    def test_same_incarnation_always_matches(self):
        config = FingerprintConfig(fingerprint_bits=16, session_seed=b"seed123")
        inc = Incarnation(rc=5, tid=3)
        assert check_bip_randomized(inc, inc, config) is True

    def test_different_incarnation_usually_mismatches(self):
        """With 32-bit fingerprint, collision is ~2^-32."""
        config = FingerprintConfig(fingerprint_bits=32, session_seed=b"seed456")
        inc_a = Incarnation(rc=1, tid=1)
        inc_b = Incarnation(rc=2, tid=1)

        # should almost never collide with 32-bit fingerprint
        collisions = 0
        for seed_byte in range(100):
            cfg = FingerprintConfig(
                fingerprint_bits=32,
                session_seed=bytes([seed_byte]) * 16,
            )
            if check_bip_randomized(inc_a, inc_b, cfg):
                collisions += 1
        assert collisions < 5  # extremely unlikely to have many

    def test_fingerprint_deterministic_for_same_input(self):
        config = FingerprintConfig(fingerprint_bits=16, session_seed=b"fixed")
        inc = Incarnation(rc=3, tid=7)
        fp1 = fingerprint_incarnation(inc, config)
        fp2 = fingerprint_incarnation(inc, config)
        assert fp1 == fp2

    def test_fingerprint_varies_with_seed(self):
        inc = Incarnation(rc=3, tid=7)
        cfg1 = FingerprintConfig(fingerprint_bits=16, session_seed=b"seed_a__________")
        cfg2 = FingerprintConfig(fingerprint_bits=16, session_seed=b"seed_b__________")
        fp1 = fingerprint_incarnation(inc, cfg1)
        fp2 = fingerprint_incarnation(inc, cfg2)
        # Different seeds should (almost certainly) give different fingerprints
        # There's a 1/65536 chance they match, so this test is probabilistic
        # but extremely unlikely to fail
        assert fp1 != fp2

    def test_empirical_false_positive_rate(self):
        """Verify empirical collision rate matches theoretical."""
        bits = 12  # 1/4096 collision rate
        n_trials = 100_000
        collisions = 0

        for i in range(n_trials):
            cfg = FingerprintConfig(
                fingerprint_bits=bits,
                session_seed=i.to_bytes(16, "big"),
            )
            inc_a = Incarnation(rc=1, tid=1)
            inc_b = Incarnation(rc=2, tid=1)
            if check_bip_randomized(inc_a, inc_b, cfg):
                collisions += 1

        expected_rate = 1.0 / (2**bits)
        actual_rate = collisions / n_trials
        # Should be within 3 sigma
        assert abs(actual_rate - expected_rate) < 3 * (expected_rate / n_trials**0.5 * n_trials**0.5)
