# How This Maps to Real Systems

You already use systems that do something similar to epoch tagging. Here is how R-Paxos relates to each one, and what gap it fills.

## etcd (Raft)

etcd tracks a `term` (leader election counter) and a `revision` (log position). When a new leader takes over, the term increments.

But etcd does not track rollbacks. If an operator restores from a snapshot, the term continues from where the snapshot was. Clients that wrote after the snapshot's revision will never know their writes were lost. They just see older data on the next read.

R-Paxos gap filled: add a `(rc, tid)` pair to the revision. After snapshot restore, increment rc. Clients that cached the old rc get a rejection and know the state diverged.

Concrete change: add a 2-byte field to etcd's `ResponseHeader` protobuf:
```protobuf
message ResponseHeader {
  uint64 cluster_id = 1;
  uint64 member_id = 2;
  int64 revision = 3;
  uint64 raft_term = 4;
  uint32 epoch_rc = 5;   // add this
  uint32 epoch_tid = 6;  // add this
}
```

## ZooKeeper

ZooKeeper uses `zxid` (64-bit transaction ID) for ordering. The high 32 bits are the epoch (leader election), low 32 bits are the counter within that epoch.

ZooKeeper has the same blind spot as etcd. A `restore` command resets state but the next leader just picks a higher epoch. Watches might fire with old data. Clients that wrote between the snapshot and the restore lose data silently.

R-Paxos gap filled: extend the zxid concept. The existing epoch (high 32 bits) handles leader election. Add a separate rollback counter to handle state rollback. When znodes are restored from a snapshot, increment the rollback counter. Any client session holding the old counter gets `SESSION_EXPIRED` (ZooKeeper's closest equivalent to STALE_EPOCH).

## CockroachDB (Multi-Raft)

CockroachDB uses hybrid logical clocks (HLC) for ordering. Each range (shard) has its own Raft group. Rollback is per-range: you restore a range from a backup.

The HLC timestamp after restore will be higher than the backup's timestamp (wall clock moved forward). But the causal ordering is broken. A transaction that committed between the backup time and the restore time is gone. Other transactions that read its writes now have phantom dependencies.

R-Paxos gap filled: attach a per-range rollback counter to the lease sequence. When a range is restored, bump the counter. Any transaction that cached the old counter for that range gets a retriable error (CRDB already has `TransactionRetryError` for similar situations).

## Kafka (Log-based)

Kafka does not do rollbacks in normal operation. But `kafka-reassign-partitions` with `--truncate` can shorten a partition log. Consumers that already consumed past the truncation point will either get `OffsetOutOfRangeException` or (worse) silently re-read from the new end.

R-Paxos gap filled: attach an epoch counter to the partition metadata. After truncation, bump it. Consumers check the epoch in each fetch response. If it changed, they know their offsets may be invalid and can reset to a known-good position rather than silently reading wrong data.

## Redis (Sentinel/Cluster)

Redis Sentinel does failover but not rollback. However, `CLUSTER FAILOVER` to a replica that is behind the old master loses writes. Redis has no mechanism to tell clients that writes were lost.

R-Paxos gap filled: add an epoch to the `CLUSTER SLOTS` response. When a failover loses data (detected by the new master having a shorter replication offset), increment the epoch. Clients that cached the old epoch retry and get current data.

## Summary table

| System | Existing ordering mechanism | Handles leader change | Handles rollback/restore |
|--------|---------------------------|----------------------|------------------------|
| etcd | revision + raft_term | Yes (term bump) | No |
| ZooKeeper | zxid (epoch.counter) | Yes (epoch bump) | No |
| CockroachDB | HLC timestamp | Yes (lease sequence) | No |
| Kafka | offset | N/A (no leader concept per consumer) | Partially (OffsetOutOfRange) |
| Redis | replication offset | Yes (runid change) | No |
| R-Paxos | (rc, tid) | Orthogonal (handled by ballot) | Yes |

The pattern: every system handles leader election. None of them handle rollback to a prior state. R-Paxos fills that gap with 2 bytes.
