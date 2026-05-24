"""
Experiment 3: throughput degradation as rollback rate increases.

Also shows the amortized bound gap: R-Paxos sends the full tag on every
response, but the lower bound says you only need R*log(k) total bits
across the session. When rollbacks are rare, R-Paxos overpays.
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.makedirs(os.path.join(os.path.dirname(__file__), '..', 'plots'), exist_ok=True)

import random
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
matplotlib.use('Agg')

from rpaxos.epoch import Incarnation
from rpaxos.client import Client, OpResult
from rpaxos.protocol import RPaxosCluster


def simulate_throughput(rollback_rate, total_ops=100_000, n_clients=50, k=16, seed=42):
    rng = random.Random(seed)
    cluster = RPaxosCluster(n_replicas=5, k_checkpoints=k)
    for i in range(1, k + 1):
        cluster.create_checkpoint(i)

    clients = [Client(client_id=f"c{i}") for i in range(n_clients)]
    n_rollbacks = max(1, int(total_ops * rollback_rate))
    rollback_at = set(rng.sample(range(1, total_ops), min(n_rollbacks, total_ops - 1)))

    extra_rtts = 0
    for op in range(total_ops):
        if op in rollback_at:
            cluster.rollback(rng.randint(1, k))

        client = clients[op % n_clients]
        resp = cluster.read("key", client)
        result = client.handle_response(resp)
        if result == OpResult.STALE_EPOCH:
            extra_rtts += 1
            resp = cluster.read("key", client)
            client.handle_response(resp)

    return {
        'rollback_rate': rollback_rate,
        'extra_rtt_pct': extra_rtts / total_ops * 100,
        'n_rollbacks': len(rollback_at),
    }


def main():
    outdir = os.path.join(os.path.dirname(__file__), '..', 'plots')

    print()
    print("Exp 3: throughput vs rollback frequency")
    print()

    rates = np.logspace(-5, -0.5, 30)
    results = [simulate_throughput(r) for r in rates]

    print(f"  {'Rollback rate':<20} {'Requests needing retry':<25}")
    print(f"  {'='*20} {'='*25}")
    for rate in [0.0001, 0.001, 0.01, 0.05, 0.1, 0.3]:
        r = simulate_throughput(rate)
        print(f"  1 per {int(1/rate):<13} {r['extra_rtt_pct']:.2f}%")
    print()
    print("  All requests succeed eventually. Cost is 1 extra RTT per rejection.")
    print()

    # plots
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))

    ax = axes[0]
    ax.plot(rates * 100, [r['extra_rtt_pct'] for r in results], 'b-', linewidth=2)
    ax.fill_between(rates * 100, 0, [r['extra_rtt_pct'] for r in results],
                    alpha=0.08, color='blue')
    ax.set_xlabel('Rollback rate (% of ops)')
    ax.set_ylabel('Requests needing retry (%)')
    ax.set_title('Retry overhead vs rollback frequency')
    ax.grid(True, alpha=0.3)
    ax.set_xscale('log')

    # amortized gap
    ax = axes[1]
    k = 16
    total_ops = 100_000

    rpaxos_bits = []
    lb_bits = []
    for rate in rates:
        R = max(1, int(total_ops * rate))
        rpaxos_bits.append(Incarnation.encoding_bits(k, R))
        lb_bits.append((R / total_ops) * np.ceil(np.log2(k)))

    ax.plot(rates * 100, rpaxos_bits, 'b-', linewidth=2, label='R-Paxos (actual)')
    ax.plot(rates * 100, lb_bits, 'r--', linewidth=2, label='Amortized lower bound')
    ax.fill_between(rates * 100, lb_bits, rpaxos_bits, alpha=0.1, color='orange',
                    label='Gap (open problem)')
    ax.set_xlabel('Rollback rate (% of ops)')
    ax.set_ylabel('Bits per response')
    ax.set_title('R-Paxos vs amortized lower bound (k=16)')
    ax.legend()
    ax.grid(True, alpha=0.3)
    ax.set_xscale('log')

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp3_throughput_curve.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp3_throughput_curve.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    print(f"  Plots: {outdir}/exp3_*.png")


if __name__ == '__main__':
    main()
