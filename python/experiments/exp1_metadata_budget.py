"""
Experiment 1: per-response metadata size, R-Paxos vs version vectors.

Compares how many bytes each approach adds to every response:
- R-Paxos (consensus): ceil(log2 k) + ceil(log2 R) bits, independent of n
- Version vectors (no consensus): n * that amount

Also shows absolute bandwidth numbers at various QPS levels.
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.makedirs(os.path.join(os.path.dirname(__file__), '..', 'plots'), exist_ok=True)
os.makedirs(os.path.join(os.path.dirname(__file__), '..', 'results'), exist_ok=True)

import json
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
matplotlib.use('Agg')

from rpaxos.epoch import Incarnation


def main():
    outdir = os.path.join(os.path.dirname(__file__), '..', 'plots')

    print()
    print("Exp 1: per-response metadata overhead")
    print()

    # concrete numbers for common setups
    print(f"  {'Setup':<40} {'R-Paxos':<12} {'Version vec':<14} {'Ratio':<8}")
    print(f"  {'='*40} {'='*12} {'='*14} {'='*8}")

    scenarios = [
        ("3 nodes, 8 checkpoints, 50 rollbacks", 3, 8, 50),
        ("5 nodes, 32 checkpoints, 100 rollbacks", 5, 32, 100),
        ("10 nodes, 64 checkpoints, 200 rollbacks", 10, 64, 200),
        ("50 nodes, 256 checkpoints, 1000 rollbacks", 50, 256, 1000),
    ]

    table_data = []
    for label, n, k, R in scenarios:
        smr_bits = Incarnation.encoding_bits(k, R)
        ec_bits = n * smr_bits
        print(f"  {label:<40} {smr_bits/8:.1f} B{'':<7} {ec_bits/8:.1f} B{'':<9} {n}x")
        table_data.append({'label': label, 'n': n, 'k': k, 'R': R,
                           'smr_bits': smr_bits, 'ec_bits': ec_bits})

    print()
    print("  R-Paxos is 1-2 bytes regardless of cluster size.")
    print("  Version vectors grow linearly with replica count.")
    print()

    # Plot: overhead vs cluster size + overhead vs k
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))

    ax = axes[0]
    n_values = [3, 5, 7, 10, 15, 20, 30, 50]
    k, R = 32, 100

    smr_bytes = [Incarnation.encoding_bits(k, R) / 8] * len(n_values)
    ec_bytes = [n * Incarnation.encoding_bits(k, R) / 8 for n in n_values]

    ax.plot(n_values, smr_bytes, 'bs-', linewidth=2, markersize=7, label='R-Paxos')
    ax.plot(n_values, ec_bytes, 'ro-', linewidth=2, markersize=7, label='Version vectors')
    ax.plot(n_values, [8] * len(n_values), 'g^--', linewidth=1.5, markersize=6,
            label='etcd (term+index)')

    ax.set_xlabel('Replicas')
    ax.set_ylabel('Bytes per response')
    ax.set_title(f'Per-response overhead (k={k}, R={R})')
    ax.legend()
    ax.grid(True, alpha=0.3)
    ax.set_xticks(n_values)

    ax = axes[1]
    k_values = [4, 8, 16, 32, 64, 128, 256]
    for R, marker in [(10, 'o-'), (100, 's-'), (1000, '^-')]:
        bits = [Incarnation.encoding_bits(k, R) / 8 for k in k_values]
        ax.plot(k_values, bits, marker, linewidth=2, markersize=6, label=f'R={R}')

    ax.axhline(y=8, color='green', linestyle='--', alpha=0.5, label='etcd (8 bytes)')
    ax.set_xlabel('Checkpoint slots (k)')
    ax.set_ylabel('Bytes per response')
    ax.set_title('R-Paxos overhead vs checkpoint depth')
    ax.legend()
    ax.grid(True, alpha=0.3)
    ax.set_xscale('log', base=2)

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp1_metadata_overhead.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp1_metadata_overhead.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    # Plot: bandwidth at scale
    fig, ax = plt.subplots(figsize=(7, 4.5))
    qps_values = np.array([1000, 5000, 10000, 50000, 100000, 500000])

    configs = [
        ('R-Paxos (k=32)', Incarnation.encoding_bits(32, 100) / 8, 'b', 's-'),
        ('etcd (8 bytes)', 8, 'g', '^--'),
        ('VV, n=5', 5 * Incarnation.encoding_bits(32, 100) / 8, 'orange', 'o-'),
        ('VV, n=20', 20 * Incarnation.encoding_bits(32, 100) / 8, 'r', 'D-'),
    ]

    for label, bpr, color, style in configs:
        ax.plot(qps_values, bpr * qps_values / 1e6, style, color=color,
                linewidth=2, markersize=6, label=label)

    ax.set_xlabel('Operations/sec')
    ax.set_ylabel('Metadata bandwidth (MB/s)')
    ax.set_title('Bandwidth consumed by metadata')
    ax.legend()
    ax.grid(True, alpha=0.3)
    ax.set_xscale('log')
    ax.set_yscale('log')

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp1_bandwidth.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp1_bandwidth.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    with open(os.path.join(os.path.dirname(__file__), '..', 'results', 'exp1_data.json'), 'w') as f:
        json.dump(table_data, f, indent=2)

    print(f"  Plots: {outdir}/exp1_*.png")


if __name__ == '__main__':
    main()
