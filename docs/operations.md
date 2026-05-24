# Operations Guide

How to pick parameters and deploy epoch tagging in production.

## Choosing k (max checkpoints)

k is the maximum number of checkpoints your system retains at any time. The rollback can target any of these k checkpoints.

| Scenario | Suggested k | Why |
|----------|------------|-----|
| etcd/ZooKeeper with daily snapshots, 7-day retention | 7 | One checkpoint per day, keep a week |
| Database with hourly WAL checkpoints | 24-48 | One or two days of hourly recovery points |
| CI/CD with tagged releases | 10-20 | Number of releases you'd realistically roll back to |
| Streaming system with periodic barriers | 100-256 | Lots of fine-grained recovery points |

If you pick k too small, you lose old recovery points. If you pick k too large, metadata gets slightly bigger (logarithmically). k=16 is a safe default for most systems.

## Choosing max_R (rollback budget)

R is how many rollbacks you expect over the lifetime of the system. You don't need to know this exactly. The encoding grows logarithmically.

| R | Extra bits | Realistic scenario |
|---|-----------|-------------------|
| 1-4 | 0-2 bits | Most production systems, rollback is rare |
| 10-100 | 4-7 bits | Testing/staging environments |
| 1000+ | 10+ bits | Something is very wrong |

In practice, set max_R to something generous (256 or 1024) and forget about it. The difference between R=100 and R=1000 is 3 bits per response. That is nothing.

## Total overhead

Formula: ceil(log2(k)) + ceil(log2(R)) bits per response.

| k | R | Bits | Bytes |
|---|---|------|-------|
| 8 | 4 | 5 | 1 |
| 16 | 16 | 8 | 1 |
| 64 | 100 | 13 | 2 |
| 256 | 1000 | 18 | 3 |

For comparison, a TCP timestamp option is 12 bytes. This is smaller than a TCP option.

## Deterministic vs fingerprint

Use deterministic (the default) unless you have all three conditions:
1. Your responses are extremely small (under 50 bytes)
2. You have many replicas and no consensus (EC mode)
3. Sessions are short (under 10k operations)

The fingerprint approach trades a small false-negative probability for fewer bits. For most systems, the deterministic tag is already so small that fingerprinting adds complexity for no real gain.

Decision rule: if n * ceil(log2(k)) + ceil(log2(R)) is more than your response payload, consider fingerprinting. Otherwise stick with deterministic.

## Deployment checklist

1. Pick k based on your checkpoint retention policy.
2. Pick R = 256 (safe default).
3. Add the epoch tag to your response wire format (2 bytes in a header or protobuf field).
4. Add a middleware/interceptor that checks the tag and returns 409/STALE_EPOCH on mismatch.
5. Add client-side retry logic: on 409, update cached epoch from response, retry once.
6. When your consensus layer performs a rollback, increment rc and set tid to the target.

That's it. No coordination between clients. No distributed state. Each client tracks its own cached epoch independently.

## Monitoring

Track these metrics:
- `epoch_rejections_total`: counter of STALE_EPOCH responses. Should spike briefly after each rollback then drop to zero.
- `epoch_current_rc`: gauge of current rollback counter. If this keeps climbing, you have a deeper problem.
- `epoch_retry_latency_seconds`: histogram of retry duration. Should be ~1 RTT.

If `epoch_rejections_total` is non-zero outside of rollback windows, a client has a bug (caching the wrong epoch or not updating from responses).

## Comparison to not doing this

Without epoch tagging, a rollback causes silent data corruption:
- Clients read stale data and don't know it
- Writes land on the wrong branch and get lost
- Ordering guarantees break silently

The alternative is "don't roll back" which is not realistic for production systems.

The other alternative is version vectors (one tag per replica). That works for EC systems but costs n times more per response.
