# Rollback Session Bounds

Companion code for "Branch Identification: Tight Metadata Bounds for Session Guarantees Under Rollback".

## Problem

You run a replicated key-value store (think etcd, ZooKeeper, Consul). Sometimes an operator rolls back the cluster to a previous checkpoint, maybe because a bad config got pushed.

After rollback, your clients can hit these bugs silently:
- A client writes `x=10`, then reads `x` back and gets `5` (the old value). No error.
- A client's write disappears because it landed on a branch that got rolled back.
- Two writes get reordered because one was on the old branch.

These are violations of session guarantees (monotonic reads, read-your-writes, etc). The system doesn't raise any error. The client just sees wrong data.

## Solution

Tag every response with a pair: `(rollback_counter, checkpoint_target)`. This takes 1-2 bytes.

When a client sends a request, it includes the tag from its last response. If the server's current tag is different (because a rollback happened), it rejects with STALE_EPOCH. The client reads the new tag from the rejection, retries, and succeeds. One extra round trip.

This repo implements that protocol (R-Paxos) and runs experiments to show:
- The overhead is tiny (1-2 bytes per response regardless of cluster size)
- During a rollback, each client gets exactly 1 rejection then recovers
- Without consensus, you'd need n times more bytes (one tag per replica)

## Running

```bash
# run all tests (python, go, rust, node)
make test

# run experiments and generate plots
make experiments

# just python
cd python && pip install -e ".[dev,experiments]" && pytest
```

## Structure

```
python/
  rpaxos/        - the protocol library
  simulator/     - event-driven cluster simulation
  validator/     - checks operation logs for guarantee violations
  experiments/   - 4 experiments, outputs to plots/
  tests/         - 73 tests
go/rpaxos/       - Go implementation (13 tests)
rust/src/        - Rust implementation (19 tests)
node/            - Node.js implementation (17 tests)
```

## Usage

The core idea: server rejects if client tag != server tag.

Python:
```python
from rpaxos import Client, Replica

# server side
replica = Replica(id=0, n_replicas=5, k_checkpoints=16)
resp = replica.handle_read("config/db_host", client_incarnation)
# if client is on old branch: returns STALE_EPOCH + current tag
# if client is current: returns the value + current tag

# client side (handles retry automatically)
client = Client(client_id="web-api-1")
resp = client.execute_with_retry(lambda inc: replica.handle_read("key", inc))
```

Go:
```go
replica := rpaxos.NewReplica(0, 5, 16)
resp := replica.HandleRead("config/db_host", clientInc)
if resp.Result == rpaxos.StaleEpoch {
    // update clientInc from resp.Incarnation, retry
}
```

## Trace validator

You have operation logs from your system. Want to check if any session guarantees were broken?

```python
from validator.checker import SessionChecker

checker = SessionChecker()
checker.add_op(session="s1", op_type="write", key="x", value="10",
               incarnation=(1, 3), timestamp=100)
checker.add_op(session="s1", op_type="read", key="x", value="5",
               incarnation=(2, 1), timestamp=200)

violations = checker.check_all()
for v in violations:
    print(v)
# RYW violation: read is on a different branch than the prior write
```

## Experiments

Run with `make experiments` or individually:

1. **Metadata size**: How many bytes per response? R-Paxos vs version vectors.
2. **Rollback disruption**: How many requests fail when a rollback fires?
3. **Throughput curve**: At what rollback rate does performance degrade?
4. **Fingerprint tradeoff**: Can smaller probabilistic tags save bandwidth?

Results go into `python/plots/`.

## License

MIT
