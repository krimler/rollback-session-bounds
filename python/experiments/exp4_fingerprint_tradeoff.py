"""
Experiment 4: deterministic tags vs probabilistic fingerprints.

With shared randomness you can use a shorter hash instead of the full
(rc, tid) pair. Tradeoff: smaller tag but nonzero probability of
missing a rollback. This experiment shows when each approach wins.
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.makedirs(os.path.join(os.path.dirname(__file__), '..', 'plots'), exist_ok=True)

import math
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
matplotlib.use('Agg')

from rpaxos.epoch import Incarnation
from rpaxos.fingerprint import FingerprintConfig, check_bip_randomized


def main():
    outdir = os.path.join(os.path.dirname(__file__), '..', 'plots')

    print()
    print("Exp 4: deterministic vs fingerprint tags")
    print()

    k = 32
    rpaxos_bits = Incarnation.encoding_bits(k, 100)

    print(f"  R-Paxos (k={k}, R=100): {rpaxos_bits} bits per response")
    print()
    print(f"  {'Session len':<14} {'Failure tol':<14} {'Fingerprint':<14} {'Wins?':<8}")
    print(f"  {'='*14} {'='*14} {'='*14} {'='*8}")

    for L in [1000, 100_000, 10_000_000]:
        for delta in [0.01, 0.001, 1e-6]:
            cfg = FingerprintConfig.for_target_failure_rate(delta, L)
            wins = "yes" if cfg.fingerprint_bits < rpaxos_bits else "no"
            print(f"  {L:<14,} {delta:<14.6f} {cfg.fingerprint_bits:<14} {wins}")
        print()

    print("  Fingerprinting rarely wins. R-Paxos is already small enough.")
    print()

    # monte carlo validation
    print("  Monte Carlo validation (10K sessions, 50 rollbacks each):")
    fp_sizes = [8, 12, 16, 20, 24, 32]
    n_sessions = 10_000
    R = 50

    empirical = []
    theoretical = []

    for fp_bits in fp_sizes:
        failures = 0
        for s in range(n_sessions):
            cfg = FingerprintConfig(fingerprint_bits=fp_bits,
                                    session_seed=s.to_bytes(16, 'big'))
            for roll in range(R):
                a = Incarnation(rc=roll, tid=(roll % k) + 1)
                b = Incarnation(rc=roll + 1, tid=((roll + 1) % k) + 1)
                if check_bip_randomized(a, b, cfg):
                    failures += 1
                    break

        emp_rate = failures / n_sessions
        theo_rate = 1 - (1 - 1 / (2**fp_bits))**R
        empirical.append(emp_rate)
        theoretical.append(theo_rate)
        print(f"    {fp_bits:>2}-bit: empirical={emp_rate*100:.3f}%, theory={theo_rate*100:.3f}%")

    print()

    # plots
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))

    ax = axes[0]
    session_lengths = np.logspace(2, 8, 50)
    for delta in [0.01, 0.001, 0.0001, 1e-6]:
        bits = [math.ceil(math.log2(L / delta)) for L in session_lengths]
        ax.plot(session_lengths, bits, linewidth=2, label=f'delta={delta}')

    for kv, color in [(16, 'gray'), (64, 'black'), (256, 'darkred')]:
        rp = Incarnation.encoding_bits(kv, 100)
        ax.axhline(y=rp, linestyle='--', color=color, alpha=0.5)
        ax.text(session_lengths[-1], rp + 0.5, f'R-Paxos k={kv}', fontsize=8, color=color)

    ax.set_xlabel('Session length (ops)')
    ax.set_ylabel('Bits per response')
    ax.set_title('Fingerprint size needed vs session length')
    ax.legend(fontsize=9)
    ax.grid(True, alpha=0.3)
    ax.set_xscale('log')
    ax.set_ylim(0, 50)

    ax = axes[1]
    ax.semilogy(fp_sizes, empirical, 'bo-', linewidth=2, markersize=7, label='Empirical')
    ax.semilogy(fp_sizes, theoretical, 'r^--', linewidth=2, markersize=7, label='Theoretical')
    ax.set_xlabel('Fingerprint bits')
    ax.set_ylabel('Session failure probability')
    ax.set_title('Failure rate vs fingerprint size')
    ax.legend()
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp4_fingerprint.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp4_fingerprint.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    print(f"  Plots: {outdir}/exp4_*.png")


if __name__ == '__main__':
    main()
