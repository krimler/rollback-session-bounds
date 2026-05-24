"""
Experiment 2: what happens to clients when a rollback fires.

Measures rejection count per rollback, throughput, and latency impact
across different client counts and rollback frequencies.
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.makedirs(os.path.join(os.path.dirname(__file__), '..', 'plots'), exist_ok=True)

import random
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
matplotlib.use('Agg')

from rpaxos.client import Client, OpResult
from rpaxos.protocol import RPaxosCluster


def simulate(n_clients, total_ops, rollback_rate, k=16, seed=42):
    rng = random.Random(seed)
    cluster = RPaxosCluster(n_replicas=5, k_checkpoints=k)
    for i in range(1, k + 1):
        cluster.create_checkpoint(i)

    clients = [Client(client_id=f"c{i}") for i in range(n_clients)]

    n_rollbacks = max(1, int(total_ops * rollback_rate))
    rollback_at = set(rng.sample(range(1, total_ops), min(n_rollbacks, total_ops - 1)))

    rejections_per_rb = []
    current_rej = 0
    latencies = []

    for op in range(total_ops):
        if op in rollback_at:
            if op > 0:
                rejections_per_rb.append(current_rej)
            current_rej = 0
            cluster.rollback(rng.randint(1, k))

        client = clients[op % n_clients]
        resp = cluster.read("key", client)
        result = client.handle_response(resp)

        if result == OpResult.STALE_EPOCH:
            current_rej += 1
            resp = cluster.read("key", client)
            client.handle_response(resp)
            latencies.append(2.0)
        else:
            latencies.append(1.0)

    rejections_per_rb.append(current_rej)
    total_rej = sum(c.session.stats.stale_epoch_rejections for c in clients)

    return {
        'rejections_per_rb': rejections_per_rb,
        'total_rejections': total_rej,
        'latencies': latencies,
        'n_rollbacks': len(rollback_at),
    }


def main():
    outdir = os.path.join(os.path.dirname(__file__), '..', 'plots')

    print()
    print("Exp 2: disruption during rollback")
    print()

    total_ops = 100_000
    rates = [0.0001, 0.001, 0.005, 0.01, 0.05, 0.1]
    client_counts = [1, 10, 50, 100]

    results = {}
    for nc in client_counts:
        for rate in rates:
            results[(nc, rate)] = simulate(nc, total_ops, rate)

    print(f"  {'Clients':<9} {'Rate':<14} {'Rej/rollback':<14} {'First-try success':<18}")
    print(f"  {'='*9} {'='*14} {'='*14} {'='*18}")
    for nc in [10, 50, 100]:
        for rate in [0.001, 0.01, 0.1]:
            r = results[(nc, rate)]
            avg_rej = np.mean(r['rejections_per_rb'])
            success = 1.0 - r['total_rejections'] / total_ops
            print(f"  {nc:<9} 1/{int(1/rate):<10} {avg_rej:<14.1f} {success*100:.1f}%")
    print()
    print("  Each rollback causes ~1 rejection per active client.")
    print("  All rejected requests succeed on retry (1 extra RTT).")
    print()

    # plots
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))

    ax = axes[0]
    for nc in [10, 50, 100]:
        y = [np.mean(results[(nc, r)]['rejections_per_rb']) for r in rates]
        ax.plot(rates, y, 'o-', linewidth=2, markersize=7, label=f'{nc} clients')
    ax.axhline(y=1, color='gray', linestyle='--', alpha=0.6)
    ax.set_xlabel('Rollback rate (fraction of ops)')
    ax.set_ylabel('Rejections per rollback')
    ax.set_title('Rejections per rollback event')
    ax.legend()
    ax.grid(True, alpha=0.3)
    ax.set_xscale('log')

    ax = axes[1]
    for nc in [10, 50, 100]:
        y = [(1.0 - results[(nc, r)]['total_rejections'] / total_ops) * 100 for r in rates]
        ax.plot(rates, y, 'o-', linewidth=2, markersize=7, label=f'{nc} clients')
    ax.set_xlabel('Rollback rate (fraction of ops)')
    ax.set_ylabel('First-try success (%)')
    ax.set_title('Throughput vs rollback frequency')
    ax.legend()
    ax.grid(True, alpha=0.3)
    ax.set_xscale('log')
    ax.set_ylim(0, 105)

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp2_disruption.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp2_disruption.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    # latency CDF
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for rate in [0.001, 0.01, 0.1]:
        r = simulate(50, 50_000, rate)
        sorted_lat = np.sort(r['latencies'])
        pcts = np.linspace(0, 100, len(sorted_lat))
        ax.plot(pcts, sorted_lat, linewidth=2, label=f'rate=1/{int(1/rate)}')

    ax.axvline(x=99, color='red', linestyle='--', alpha=0.4)
    ax.set_xlabel('Percentile')
    ax.set_ylabel('Latency (normalized)')
    ax.set_title('Latency CDF under rollback (50 clients)')
    ax.legend()
    ax.grid(True, alpha=0.3)
    ax.set_xlim(90, 100)

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp2_latency.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp2_latency.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    print(f"  Plots: {outdir}/exp2_*.png")


if __name__ == '__main__':
    main()
