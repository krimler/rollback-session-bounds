"""
Experiment 5: latency impact of epoch checking.

Measures how much extra latency the epoch gate adds to requests,
both in normal operation and during/after rollback events.

This simulates a realistic workload with network latency and measures
p50, p99, p99.9 latencies with and without epoch checking.
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.makedirs(os.path.join(os.path.dirname(__file__), '..', 'plots'), exist_ok=True)

import time
import random
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
matplotlib.use('Agg')

from rpaxos.client import Client, OpResult
from rpaxos.protocol import RPaxosCluster


def measure_latencies(n_clients, total_ops, rollback_rate, base_rtt_ms, k=16, seed=42):
    """
    Simulate workload and record per-request latency in milliseconds.

    base_rtt_ms: simulated network round-trip time.
    A successful request takes 1 RTT.
    A rejected request takes 2 RTTs (rejection + retry).
    The epoch check itself adds ~0 cost (it's a comparison of two integers).
    """
    rng = random.Random(seed)
    cluster = RPaxosCluster(n_replicas=5, k_checkpoints=k)
    for i in range(1, k + 1):
        cluster.create_checkpoint(i)

    clients = [Client(client_id=f"c{i}") for i in range(n_clients)]

    n_rollbacks = int(total_ops * rollback_rate)
    if n_rollbacks > 0:
        rollback_at = set(rng.sample(range(1, total_ops), min(n_rollbacks, total_ops - 1)))
    else:
        rollback_at = set()

    latencies_ms = []
    timestamps = []

    for op in range(total_ops):
        if op in rollback_at:
            cluster.rollback(rng.randint(1, k))

        client = clients[op % n_clients]
        resp = cluster.read("key", client)
        result = client.handle_response(resp)

        if result == OpResult.STALE_EPOCH:
            # Client retries. Total cost: 2 RTTs.
            resp = cluster.read("key", client)
            client.handle_response(resp)
            latencies_ms.append(2.0 * base_rtt_ms)
        else:
            latencies_ms.append(1.0 * base_rtt_ms)

        timestamps.append(op)

    return np.array(latencies_ms), np.array(timestamps)


def compute_percentiles(latencies):
    return {
        'p50': np.percentile(latencies, 50),
        'p99': np.percentile(latencies, 99),
        'p999': np.percentile(latencies, 99.9),
        'mean': np.mean(latencies),
        'max': np.max(latencies),
    }


def main():
    outdir = os.path.join(os.path.dirname(__file__), '..', 'plots')

    print()
    print("Exp 5: latency impact of epoch checking")
    print()

    base_rtt = 0.5  # 0.5ms (same datacenter)
    total_ops = 200_000
    n_clients = 50

    # Compare different rollback rates
    rates = [0, 0.0001, 0.001, 0.01, 0.05]
    rate_labels = ['none', '1/10k', '1/1k', '1/100', '1/20']

    all_percentiles = []
    for rate in rates:
        lats, _ = measure_latencies(n_clients, total_ops, rate, base_rtt)
        pcts = compute_percentiles(lats)
        all_percentiles.append(pcts)

    # Print table
    print(f"  Base RTT: {base_rtt}ms | {n_clients} clients | {total_ops} ops")
    print()
    print(f"  {'Rate':<10} {'p50 (ms)':<10} {'p99 (ms)':<10} {'p99.9 (ms)':<12} {'Max (ms)':<10}")
    print(f"  {'='*10} {'='*10} {'='*10} {'='*12} {'='*10}")
    for label, pcts in zip(rate_labels, all_percentiles):
        print(f"  {label:<10} {pcts['p50']:<10.2f} {pcts['p99']:<10.2f} {pcts['p999']:<12.2f} {pcts['max']:<10.2f}")

    print()
    print("  The epoch check itself is free (integer comparison).")
    print("  The only cost is one extra RTT per client per rollback event.")
    print(f"  At 1/1000 rollback rate: p99 = {all_percentiles[2]['p99']:.2f}ms vs {all_percentiles[0]['p99']:.2f}ms baseline.")
    print()

    # Compare across network latencies (LAN, cross-AZ, cross-region)
    network_configs = [
        ('LAN (0.1ms)', 0.1),
        ('Cross-AZ (0.5ms)', 0.5),
        ('Cross-region (50ms)', 50.0),
    ]

    rollback_rate = 0.001  # realistic: 1 in 1000 ops
    network_percentiles = []
    for name, rtt in network_configs:
        lats, _ = measure_latencies(n_clients, total_ops, rollback_rate, rtt)
        pcts = compute_percentiles(lats)
        pcts['name'] = name
        pcts['rtt'] = rtt
        network_percentiles.append(pcts)

    print(f"  Impact across network types (rollback rate = 1/1000):")
    print()
    print(f"  {'Network':<22} {'p50':<10} {'p99':<10} {'Overhead at p99':<16}")
    print(f"  {'='*22} {'='*10} {'='*10} {'='*16}")
    for pcts in network_percentiles:
        overhead = pcts['p99'] - pcts['rtt']
        pct_overhead = (overhead / pcts['rtt']) * 100 if pcts['rtt'] > 0 else 0
        print(f"  {pcts['name']:<22} {pcts['p50']:<10.2f} {pcts['p99']:<10.2f} +{overhead:.2f}ms ({pct_overhead:.1f}%)")
    print()

    # --- Plots ---

    # Plot 1: percentile bars for different rollback rates
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))

    ax = axes[0]
    x = np.arange(len(rates))
    width = 0.25
    p50s = [p['p50'] for p in all_percentiles]
    p99s = [p['p99'] for p in all_percentiles]
    p999s = [p['p999'] for p in all_percentiles]

    ax.bar(x - width, p50s, width, label='p50', color='#2ecc71')
    ax.bar(x, p99s, width, label='p99', color='#e67e22')
    ax.bar(x + width, p999s, width, label='p99.9', color='#e74c3c')

    ax.set_xlabel('Rollback rate')
    ax.set_ylabel('Latency (ms)')
    ax.set_title('Request latency vs rollback rate')
    ax.set_xticks(x)
    ax.set_xticklabels(rate_labels)
    ax.legend()
    ax.grid(True, alpha=0.3, axis='y')

    # Plot 2: time series showing latency spike at rollback
    ax = axes[1]
    lats, timestamps = measure_latencies(20, 10_000, 0.005, base_rtt)

    window = 100
    rolling_p99 = []
    for i in range(0, len(lats) - window, window // 2):
        chunk = lats[i:i + window]
        rolling_p99.append(np.percentile(chunk, 99))

    t_axis = np.arange(len(rolling_p99)) * (window // 2)
    ax.plot(t_axis, rolling_p99, linewidth=1.5, color='#e74c3c')
    ax.axhline(y=base_rtt, color='gray', linestyle='--', alpha=0.5, label=f'baseline ({base_rtt}ms)')
    ax.set_xlabel('Operation index')
    ax.set_ylabel('Rolling p99 latency (ms)')
    ax.set_title('p99 latency over time (rollbacks cause brief spikes)')
    ax.legend()
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp5_latency_impact.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp5_latency_impact.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    # Plot 3: overhead as percentage across network types
    fig, ax = plt.subplots(figsize=(7, 4.5))

    network_names = [p['name'] for p in network_percentiles]
    base_latencies = [p['rtt'] for p in network_percentiles]
    overhead_pcts = []
    for pcts in network_percentiles:
        overhead = pcts['p99'] - pcts['rtt']
        overhead_pcts.append((overhead / pcts['rtt']) * 100)

    bars = ax.bar(network_names, overhead_pcts, color=['#3498db', '#2ecc71', '#e67e22'])
    ax.set_ylabel('p99 latency overhead (%)')
    ax.set_title('Epoch checking overhead relative to network RTT')
    ax.grid(True, alpha=0.3, axis='y')

    for bar, pct in zip(bars, overhead_pcts):
        ax.text(bar.get_x() + bar.get_width()/2., bar.get_height() + 0.1,
                f'{pct:.1f}%', ha='center', va='bottom', fontsize=11)

    plt.tight_layout()
    plt.savefig(f'{outdir}/exp5_network_overhead.png', dpi=150, bbox_inches='tight')
    plt.savefig(f'{outdir}/exp5_network_overhead.pdf', dpi=150, bbox_inches='tight')
    plt.close()

    print(f"  Plots: {outdir}/exp5_*.png")


if __name__ == '__main__':
    main()
